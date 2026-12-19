"""
L2 大模型语义精筛与定制提案生成模块。

核心能力：
1. 读取本地个人简历画像（config/profile.md）；
2. 调用 OpenAI 兼容接口（支持 DeepSeek / OpenAI / Gemini / 通义千问）进行语义匹配打分；
3. 输出中文摘要、风险避坑提示、以及可直接复制提交的英文定制 Proposal；
4. 代码层强制清洗 '<' 与 '>' 字符并控制字符长度，杜绝触发 Upwork HTML 校验拦截。
"""

import json
import re
from pathlib import Path
from typing import Optional

from loguru import logger
from openai import OpenAI

from src.config import AIConfig, SecretsConfig
from src.models import AIAnalysisResult, JobItem


# 海外雇主高度反感的 AI 味套话与模板开场白黑名单（用于 Lint 校验与日志提醒）
BANNED_AI_PHRASES: tuple[str, ...] = (
    "i hope this finds you well",
    "i hope this message finds you well",
    "i came across your posting",
    "i am writing to apply",
    "dear hiring manager",
    "i'm excited to apply",
    "i am excited to apply",
    "delve",
    "tapestry",
    "testament",
    "synergy",
    "cutting-edge",
    "game-changer",
    "passionate about",
)

# 常见的机械模板开场白正则（若大模型偶发输出，后处理自动剥离）
_FILLER_OPENER_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"^\s*dear\s+hiring\s+manager\s*[,:\-!]?\s*", re.IGNORECASE),
    re.compile(r"^\s*i\s+hope\s+this\s+(?:message\s+)?finds\s+you\s+well[\.!,\s]*", re.IGNORECASE),
    re.compile(r"^\s*i\s+came\s+across\s+your\s+(?:job\s+)?posting[^.\n]*\.\s*", re.IGNORECASE),
)

# 站外联系方式正则（Upwork / Freelancer 平台严禁在提案中附带站外联系方式）
_CONTACT_INFO_PATTERN = re.compile(
    r"([a-zA-Z0-9_.+-]+@[a-zA-Z0-9-]+\.[a-zA-Z0-9-.]+|whatsapp|telegram|wechat|skype|@\w{3,})",
    re.IGNORECASE,
)


def lint_proposal_text(text: str) -> list[str]:
    """
    对英文提案执行“去 AI 味与平台合规”静态检查（借鉴开源竞标 Skill 的 Lint 钩子）。

    检查维度：
    1. 是否包含长/短破折号（— / –）；
    2. 是否残留尖括号（< / >）；
    3. 是否命中 AI 高频套话黑名单；
    4. 是否误含站外联系方式（邮箱 / WhatsApp / Telegram / WeChat 等）。

    返回：
        发现的问题列表；为空列表表示全部通过
    """
    issues: list[str] = []
    if not text:
        return issues

    if "—" in text or "–" in text:
        issues.append("包含英文破折号（— 或 –）")
    if "<" in text or ">" in text:
        issues.append("包含尖括号（< 或 >）")

    lower_text = text.lower()
    for phrase in BANNED_AI_PHRASES:
        if phrase in lower_text:
            issues.append(f"命中 AI 套话黑名单: '{phrase}'")

    if _CONTACT_INFO_PATTERN.search(text):
        issues.append("疑似包含站外联系方式（违反平台合规政策）")

    return issues


def sanitize_proposal_text(text: str, max_chars: Optional[int] = None) -> str:
    """
    清洗提案文本，兼顾平台合规（消除 < >）与去 AI 味排版（消除 — / – 与模板废话），并始终保留完整内容。

    规则：
    1. 将 "<100ms" 这类尖括号替换为 "under "，将 ">" 替换为 "over "，避免被判为 HTML 标签；
    2. 将英文长/短破折号（— / –）替换为自然逗号或连字符，消除最明显的 AI 排版特征；
    3. 剥离偶发生成的模板开场白（如 Dear Hiring Manager / I hope this finds you well）；
    4. 规范多余空格与空行，绝不做 "..." 硬截断，确保推送的英文提案可直接完整复制提交。
    """
    if not text:
        return ""

    # 1. 替换箭头与比较符号，彻底消除 < 和 > 字符
    cleaned = text.replace("->", " to ").replace("<-", " from ")
    cleaned = re.sub(r"<\s*(\d)", r"under \1", cleaned)
    cleaned = re.sub(r">\s*(\d)", r"over \1", cleaned)
    cleaned = cleaned.replace("<", "").replace(">", "")

    # 2. 消除英文长破折号（—）与短破折号（–）：数字区间用 "-"，句中停顿用 ", "
    cleaned = re.sub(r"(\d)\s*[—–]\s*(\d)", r"\1-\2", cleaned)
    cleaned = re.sub(r"\s*[—–]\s*", ", ", cleaned)

    # 3. 剥离机械模板开场白
    for pattern in _FILLER_OPENER_PATTERNS:
        cleaned = pattern.sub("", cleaned)

    # 4. 合并多余空格与超过 2 个的连续换行符（保留完整正文，不做省略号截断）
    cleaned = re.sub(r"[ \t]{2,}", " ", cleaned)
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned).strip()
    _ = max_chars  # 保留参数签名兼容旧调用方；长度通过 Prompt 引导控制，不再硬截断
    return cleaned


def list_available_skills(skills_dir: str = ".agents/skills") -> list[str]:
    """扫描本地 skills 目录，返回所有包含 SKILL.md 的可用竞标 Skill 名称列表。"""
    root = Path(skills_dir)
    if not root.exists() or not root.is_dir():
        return []
    return sorted(
        entry.name
        for entry in root.iterdir()
        if entry.is_dir() and (entry / "SKILL.md").is_file()
    )


def _strip_markdown_frontmatter(text: str) -> str:
    """移除 SKILL.md 顶部的 YAML Frontmatter（--- ... ---），仅保留正文规则供大模型使用。"""
    stripped = text.lstrip()
    if not stripped.startswith("---"):
        return text.strip()
    match = re.match(r"^---\s*\n.*?\n---\s*\n?", stripped, flags=re.DOTALL)
    if match:
        return stripped[match.end() :].strip()
    return text.strip()


class AIJobAnalyzer:
    """基于大模型的项目匹配度评估与英文提案生成器。"""

    def __init__(self, ai_config: AIConfig, secrets: SecretsConfig) -> None:
        """
        初始化大模型分析器。

        参数：
            ai_config: AI 评分阈值、长度上限、画像路径与竞标 Skill 配置
            secrets: 大模型 API Key、Base URL 与模型名
        """
        self.config = ai_config
        self.secrets = secrets
        self.profile_text = self._load_profile(ai_config.profile_path)
        self.proposal_skill_name, self.proposal_skill_text = self._load_proposal_skill(
            ai_config.proposal_skill,
            ai_config.skills_dir,
        )
        self._client: Optional[OpenAI] = None

        if secrets.llm_api_key:
            self._client = OpenAI(
                api_key=secrets.llm_api_key,
                base_url=secrets.llm_base_url,
                timeout=45.0,
            )

    @staticmethod
    def _load_profile(profile_path: str) -> str:
        """加载本地个人简历能力画像文件内容。"""
        path = Path(profile_path)
        if not path.exists():
            logger.warning(f"[AIAnalyzer] 未找到个人画像文件 {profile_path}，将使用空画像")
            return ""
        return path.read_text(encoding="utf-8").strip()

    @staticmethod
    def _load_proposal_skill(skill_spec: str, skills_dir: str = ".agents/skills") -> tuple[str, str]:
        """
        按配置加载竞标提案 Skill 正文。

        支持两种写法：
        1. Skill 名称（如 'upwork-proposal-writing-skill'），从 <skills_dir>/<name>/SKILL.md 读取；
        2. 直接填写 SKILL.md 文件路径（相对路径或绝对路径）。

        返回：
            (skill_name, skill_body)；若未找到对应文件则返回 (skill_name 或 'builtin-default', "")
        """
        spec = (skill_spec or "").strip()
        if not spec:
            return "builtin-default", ""

        candidate_path: Optional[Path] = None
        skill_name = spec

        # 1. 优先支持直接传入 SKILL.md 文件路径
        direct_path = Path(spec)
        if direct_path.is_file():
            candidate_path = direct_path
            skill_name = direct_path.parent.name if direct_path.name.upper() == "SKILL.MD" else direct_path.stem
        else:
            # 2. 按名称从 skills_dir/<name>/SKILL.md 查找
            named_path = Path(skills_dir) / spec / "SKILL.md"
            if named_path.is_file():
                candidate_path = named_path
                skill_name = spec

        if candidate_path is None:
            available = list_available_skills(skills_dir)
            logger.warning(
                f"[AIAnalyzer] 未找到竞标 Skill '{spec}'（目录: {skills_dir}，可用: {available}），"
                "将回退至内置默认提案规范"
            )
            return f"{spec}(fallback)", ""

        body = _strip_markdown_frontmatter(candidate_path.read_text(encoding="utf-8"))
        logger.info(f"[AIAnalyzer] 已加载竞标提案 Skill: {skill_name} ({candidate_path})")
        return skill_name, body

    def analyze(self, job: JobItem) -> Optional[AIAnalysisResult]:
        """
        调用大模型分析项目匹配度并生成定制英文提案。

        参数：
            job: 已通过 L1 过滤的标准化项目

        返回：
            AIAnalysisResult 实例；若未配置密钥或调用异常则返回 None
        """
        if not self.config.enabled:
            return None

        if self._client is None:
            logger.warning("[AIAnalyzer] 未配置 LLM_API_KEY，无法执行 AI 精筛与提案生成")
            return None

        system_prompt = self._build_system_prompt()
        user_prompt = self._build_user_prompt(job)

        try:
            response = self._client.chat.completions.create(
                model=self.secrets.llm_model,
                temperature=self.config.temperature,
                response_format={"type": "json_object"},
                messages=[
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt},
                ],
            )
            content = response.choices[0].message.content or ""
            raw_json = self._extract_json_object(content)
            result = AIAnalysisResult.model_validate(raw_json)

            # 对英文提案做安全字符与去 AI 味排版清洗（保留完整内容，不做省略号截断）
            result.proposal_en = sanitize_proposal_text(
                result.proposal_en, max_chars=self.config.max_proposal_chars
            )
            if len(result.proposal_en) > self.config.max_proposal_chars:
                logger.debug(
                    f"[AIAnalyzer] 提案长度 ({len(result.proposal_en)} 字符) 略高于建议值 "
                    f"{self.config.max_proposal_chars}，已保留完整内容 (job_id={job.external_id})"
                )

            # 同步提案译文目标语言与译文内容（若配置留空则不输出译文）
            target_lang = self.config.proposal_translation_language.strip()
            result.proposal_translation_language = target_lang
            if target_lang:
                translation = (result.proposal_translation or result.proposal_zh).strip()
                result.proposal_translation = translation
                result.proposal_zh = translation
            else:
                result.proposal_translation = ""
                result.proposal_zh = ""

            # 记录本次使用的竞标 Skill 名称，便于推送展示与数据库效果对比
            result.proposal_skill = self.proposal_skill_name

            # 运行静态 Lint 校验，若有残留问题记录告警日志便于持续优化 Prompt
            lint_issues = lint_proposal_text(result.proposal_en)
            if lint_issues:
                logger.warning(
                    f"[AIAnalyzer] 提案 Lint 提示 (job_id={job.external_id}): {'; '.join(lint_issues)}"
                )
            return result
        except Exception as exc:
            logger.error(f"[AIAnalyzer] 分析项目失败 (job_id={job.external_id}): {exc}")
            return None

    def extract_job_metadata(self, raw_text: str) -> dict[str, object]:
        """
        从用户整页复制粘贴（Cmd+A）的杂乱文本中，调用大模型自动抽离干净的项目元信息：
        title、budget_text、client_country、skills、clean_description。
        """
        fallback_lines = [line.strip() for line in raw_text.splitlines() if len(line.strip()) >= 4]
        fallback_title = (fallback_lines[0][:120] if fallback_lines else "导入项目").strip()
        fallback = {
            "title": fallback_title,
            "budget_text": None,
            "client_country": None,
            "skills": [],
            "clean_description": raw_text.strip()[:3500],
        }
        if self._client is None or not raw_text.strip():
            return fallback

        system_prompt = (
            "你是一个精准的网页招聘信息抽取器。用户会粘贴从 Upwork、Freelancer、猿急送或电鸭等网站整页复制的文本（可能夹杂导航栏、按钮、侧边栏广告等噪音）。\n"
            "请忽略所有导航和页脚噪音，严格返回一个合法 JSON 对象：\n"
            "{\n"
            '  "title": "项目核心标题（简洁准确，不超过 120 字符）",\n'
            '  "budget_text": "预算或薪资范围（如 USD 500 - 1000 / $45/hr / ¥3000，未提及返回 null）",\n'
            '  "client_country": "雇主所在国家或城市（如 United States / Australia / 北京，未提及返回 null）",\n'
            '  "skills": ["提取出的核心技能标签1", "技能标签2"],\n'
            '  "clean_description": "去除网页噪音后的完整核心需求描述（务必保留防机器人暗号、必答问题与全部技术要求）"\n'
            "}"
        )
        try:
            response = self._client.chat.completions.create(
                model=self.secrets.llm_model,
                temperature=0.1,
                response_format={"type": "json_object"},
                messages=[
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": raw_text[:6000]},
                ],
            )
            content = response.choices[0].message.content or ""
            parsed = self._extract_json_object(content)
            title = str(parsed.get("title") or "").strip() or fallback_title
            budget_text = str(parsed.get("budget_text") or "").strip() or None
            client_country = str(parsed.get("client_country") or "").strip() or None
            raw_skills = parsed.get("skills")
            skills = (
                [str(s).strip() for s in raw_skills if str(s).strip()][:15]
                if isinstance(raw_skills, list)
                else []
            )
            clean_desc = str(parsed.get("clean_description") or "").strip() or raw_text.strip()[:3500]
            return {
                "title": title[:200],
                "budget_text": budget_text,
                "client_country": client_country,
                "skills": skills,
                "clean_description": clean_desc[:3500],
            }
        except Exception as exc:
            logger.warning(f"[AIAnalyzer] 整页文本元信息抽取失败，已回退原文解析: {exc}")
            return fallback

    def _build_system_prompt(self) -> str:
        """构建包含个人履历、当前启用竞标 Skill 规范与去 AI 味硬约束的 System Prompt。"""
        target_lang = self.config.proposal_translation_language.strip()
        if target_lang:
            translation_field_desc = (
                f"将上面 proposal_en 逐句完整、准确地翻译为{target_lang}"
                f"（保留段落结构与全部细节，禁止概括缩水或省略截断，便于用户核对英文提案准确含义）"
            )
        else:
            translation_field_desc = "当前未开启提案翻译，直接返回空字符串 \"\""

        if self.proposal_skill_text:
            skill_section = (
                f"当前启用的竞标提案 Skill 为【{self.proposal_skill_name}】，"
                f"你必须严格按照以下 Skill 规范执行需求评估、红旗风控与英文提案撰写：\n"
                f"---\n"
                f"{self.proposal_skill_text}\n"
                f"---\n"
            )
            proposal_rule_desc = (
                f"可直接提交给客户的完整定制英文 Proposal（尽量控制在 {self.config.max_proposal_chars} 字符左右，"
                f"务必完整收尾，绝不使用 '...' 省略或半截中断）。必须严格遵循上方【{self.proposal_skill_name}】Skill 的全部结构、"
                f"语气与自检要求；同时严守平台通用红线：若有防机器人暗号须置于第一行，严禁出现 '—'、'–'、'<'、'>'（用 'under' / 'over' 替代），"
                f"严禁出现 delve / tapestry / testament / synergy / cutting-edge / game-changer / passionate about / "
                f"I hope this finds you well / I came across your posting / I am writing to apply / Dear Hiring Manager，"
                f"严禁附带任何站外联系方式（邮箱/微信/WhatsApp/Telegram），署名使用候选人画像中的英文署名（若画像未提供则不写具体人名）。"
            )
        else:
            skill_section = ""
            proposal_rule_desc = (
                f"可直接提交给客户的完整定制英文 Proposal（建议 110-160 英文词，尽量控制在 {self.config.max_proposal_chars} 字符左右，"
                f"务必完整收尾，绝不使用 '...' 省略或半截中断）。必须严格遵循【五步法 + 去 AI 味硬规范】：1) 暗号优先：若需求中埋有防机器人暗号/指定开头词，"
                f"必须放在最开头第一行；否则用极简自然称呼（如 Hi,），不浪费前两行预览区；2) Hook（首句直击痛点）：第一句直接切入客户最核心的技术/业务问题，"
                f"禁止任何模板开场白；3) Proof（精准量化背书）：从画像中挑选最对口的 1-2 个真实量化成果，不泛泛吹嘘；4) Action Plan（极简 2-3 步执行方案）："
                f"给出针对本项目的具体技术落地步骤，若客户列了必答问题（工期/报价/案例/方案）必须逐条回应；5) Low-Friction CTA（轻提问收尾）："
                f"结尾提 1 个具体且容易回答的范围澄清问题，保持平等的同行顾问（peer-to-peer）语气；6) 硬禁令：严禁出现 '—'、'–'、'<'、'>'（用 'under' / 'over' 替代），"
                f"严禁出现 delve / tapestry / testament / synergy / cutting-edge / game-changer / passionate about / I hope this finds you well / "
                f"I came across your posting / I am writing to apply / Dear Hiring Manager，严禁附带任何站外联系方式（邮箱/微信/WhatsApp/Telegram），"
                f"署名使用候选人画像中的英文署名（若画像未提供则不写具体人名）。"
            )

        return f"""你是一位经验丰富的海外自由职业投标顾问（Top 3% 专家水准），专门协助资深全栈、数据与 AI 工程师筛选高价值软件外包项目，并撰写高转化率、自然克制、无 AI 套话的英文 Proposal。

以下是候选人的真实履历与能力画像（请严格基于此信息，绝不捏造不存在的经历）：
---
{self.profile_text}
---

{skill_section}请根据客户发布的项目需求，严格输出一个合法 JSON 对象，字段必须完全符合以下格式：
{{
  "match_score": 0到100的整数，评估技术匹配度、商业价值与中标可行性,
  "is_recommended": true 或 false,
  "matched_skills": ["命中的核心技术栈1", "核心技术栈2"],
  "summary_zh": "用简洁中文概括客户核心诉求、交付物及隐性痛点（支持翻译西语/阿语/印尼语等任意语种，80-150字）",
  "risk_flags": ["潜在风险或避坑提示，如无明显风险可返回空数组 []"],
  "proposal_en": "{proposal_rule_desc}",
  "proposal_translation": "{translation_field_desc}"
}}

打分参考标准：
- 85-100 分：技术高度匹配、需求清晰、预算合理、竞争适中，强烈推荐立即投标；
- 75-84 分：匹配度良好、可胜任且具备交付优势，推荐投标；
- 50-74 分：部分匹配，或预算偏低/需求较模糊；
- 0-49 分：方向不符、严重低价内卷或存在明显风险。
"""

    @staticmethod
    def _build_user_prompt(job: JobItem) -> str:
        """组装单个项目的完整上下文喂给大模型。"""
        skills_str = ", ".join(job.skills) if job.skills else "未提供"
        bid_str = str(job.bid_count) if job.bid_count is not None else "未知"
        pay_str = (
            "已验证"
            if job.payment_verified is True
            else ("未验证" if job.payment_verified is False else "未知")
        )
        return (
            f"来源平台：{job.platform}\n"
            f"项目标题：{job.title}\n"
            f"预算范围：{job.format_budget()}\n"
            f"当前已投标人数：{bid_str}\n"
            f"雇主付款验证：{pay_str}\n"
            f"雇主国家：{job.client_country or '未知'}\n"
            f"技能标签：{skills_str}\n"
            f"项目链接：{job.url}\n\n"
            f"项目详细需求：\n{job.description[:3500]}"
        )

    @staticmethod
    def _extract_json_object(content: str) -> dict:
        """兼容部分模型在 JSON 外包裹 Markdown 代码块的情况，安全提取 JSON 字典。"""
        text = content.strip()
        if text.startswith("```"):
            text = re.sub(r"^```(?:json)?\s*", "", text)
            text = re.sub(r"\s*```$", "", text)
        return json.loads(text)
