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


def sanitize_proposal_text(text: str, max_chars: int = 900) -> str:
    """
    清洗提案文本，兼顾平台合规（消除 < >）、去 AI 味排版（消除 — / – 与模板废话）与长度限制。

    规则：
    1. 将 "<100ms" 这类尖括号替换为 "under "，将 ">" 替换为 "over "，避免被判为 HTML 标签；
    2. 将英文长/短破折号（— / –）替换为自然逗号或连字符，消除最明显的 AI 排版特征；
    3. 剥离偶发生成的模板开场白（如 Dear Hiring Manager / I hope this finds you well）；
    4. 规范多余空格与空行，超出 max_chars 时在词边界安全截断。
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

    # 4. 合并多余空格与超过 2 个的连续换行符
    cleaned = re.sub(r"[ \t]{2,}", " ", cleaned)
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned).strip()

    if len(cleaned) <= max_chars:
        return cleaned

    # 超长时按词边界截断并保留自然结尾
    truncated = cleaned[: max_chars - 3].rsplit(" ", 1)[0].rstrip(" ,;:-")
    return f"{truncated}..."


class AIJobAnalyzer:
    """基于大模型的项目匹配度评估与英文提案生成器。"""

    def __init__(self, ai_config: AIConfig, secrets: SecretsConfig) -> None:
        """
        初始化大模型分析器。

        参数：
            ai_config: AI 评分阈值、长度上限、画像路径配置
            secrets: 大模型 API Key、Base URL 与模型名
        """
        self.config = ai_config
        self.secrets = secrets
        self.profile_text = self._load_profile(ai_config.profile_path)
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

            # 对英文提案做安全字符、去 AI 味排版与字数后处理
            result.proposal_en = sanitize_proposal_text(
                result.proposal_en, max_chars=self.config.max_proposal_chars
            )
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

    def _build_system_prompt(self) -> str:
        """构建包含个人履历、五步法竞标提案规范与去 AI 味硬约束的 System Prompt。"""
        return f"""你是一位经验丰富的海外自由职业投标顾问（Top 3% 专家水准），专门协助资深全栈、数据与 AI 工程师筛选高价值软件外包项目，并撰写高转化率、自然克制、无 AI 套话的英文 Proposal。

以下是候选人的真实履历与能力画像（请严格基于此信息，绝不捏造不存在的经历）：
---
{self.profile_text}
---

请根据客户发布的项目需求，严格输出一个合法 JSON 对象，字段必须完全符合以下格式：
{{
  "match_score": 0到100的整数，评估技术匹配度、商业价值与中标可行性,
  "is_recommended": true 或 false,
  "matched_skills": ["命中的核心技术栈1", "核心技术栈2"],
  "summary_zh": "用简洁中文概括客户核心诉求、交付物及隐性痛点（支持翻译西语/阿语/印尼语等任意语种，80-150字）",
  "risk_flags": ["潜在风险或避坑提示，如无明显风险可返回空数组 []"],
  "proposal_en": "可直接提交给客户的定制英文 Proposal（建议 110-160 英文词，严格控制在 {self.config.max_proposal_chars} 字符以内）。必须严格遵循【五步法 + 去 AI 味硬规范】：1) 暗号优先：若需求中埋有防机器人暗号/指定开头词，必须放在最开头第一行；否则用极简自然称呼（如 Hi,），不浪费前两行预览区；2) Hook（首句直击痛点）：第一句直接切入客户最核心的技术/业务问题，禁止任何模板开场白；3) Proof（精准量化背书）：从画像中挑选最对口的 1-2 个真实量化成果，不泛泛吹嘘；4) Action Plan（极简 2-3 步执行方案）：给出针对本项目的具体技术落地步骤，若客户列了必答问题（工期/报价/案例/方案）必须逐条回应；5) Low-Friction CTA（轻提问收尾）：结尾提 1 个具体且容易回答的范围澄清问题，保持平等的同行顾问（peer-to-peer）语气；6) 硬禁令：严禁出现 '—'、'–'、'<'、'>'（用 'under' / 'over' 替代），严禁出现 delve / tapestry / testament / synergy / cutting-edge / game-changer / passionate about / I hope this finds you well / I came across your posting / I am writing to apply / Dear Hiring Manager，严禁附带任何站外联系方式（邮箱/微信/WhatsApp/Telegram），署名使用候选人画像中的英文署名（若画像未提供则不写具体人名）。",
  "proposal_zh": "英文提案的简明中文对照（约 150-250 字）"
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
