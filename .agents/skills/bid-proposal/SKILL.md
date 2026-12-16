---
name: bid-proposal
description: >-
  针对 Freelancer.com、Upwork、Shopify 建站与海外软件外包项目，基于本地个人能力画像
  （config/profile.md）撰写、精修或评审高转化率英文竞标提案（Proposal / Cover Letter / Bid）。
  采用海外 Top 3% 自由职业者验证的五步法（Five-Move Method）与去 AI 味硬规范（Anti-AI-Slop），
  自动识别防机器人暗号、必答问题与红旗风险。当用户贴出外包项目需求并要求写提案、改提案、评估是否值得投标时使用。
---

# 竞标提案专家 Skill（Bid Proposal Writer）

本 Skill 融合了 GitHub 成熟开源竞标 Skill（`upwork-proposal-writing-skill`、`upwork-skills`、`upwork-proposal-generator`）的核心方法论与 `BidScout` 实战规范，用于生成自然克制、无 AI 套话、高回复率的英文竞标提案。

---

## 执行流程（SOP）

### Step 1：加载候选人真实履历（严禁捏造）
1. 优先读取工作区中的 `config/profile.md`（若不存在则读取 `config/profile.example.md` 并提示用户补充真实履历）。
2. 仅引用画像中真实存在的技术栈、量化成果与英文署名，**严禁编造不存在的项目经历或夸大指标**。
3. 严禁泄露其他客户的隐私信息或未公开报价。

### Step 2：需求拆解与风控扫描
在动笔前，先对客户需求执行快速扫描：
1. **防机器人暗号（Screening Keyword）**：检查需求中是否埋有指定开头词或验证暗号（如 `"Start your proposal with BLUE"`、`"Include the word rocket"`）。若有，**必须放在英文提案最开头第一行**。
2. **必答问题清单**：提取客户明确要求回答的问题（工期、报价、案例链接、技术方案、时区/沟通方式），后续必须逐条回应。
3. **核心痛点与隐性诉求**：区分表面需求（如“修一个慢页面”）与真实业务目标（如“提升转化率/降低云账单/尽快上线”）。
4. **红旗风险提示（Red Flags）**：识别预算明显过低、需求极度模糊、未验证付款、要求先免费做 Demo、或涉及不偏好方向等风险。

### Step 3：按五步法（Five-Move Method）撰写英文提案
保持**平等的同行技术顾问（Peer-to-Peer）**语气——不卑不亢、直接专业、聚焦落地：

1. **Move 1 — 暗号与极简称呼（Greeting）**
   - 若有暗号：第一行放暗号。
   - 称呼极简：`Hi [Client Name],`（若未知客户姓名则用 `Hi,`），绝不浪费平台列表页前两行预览区。
2. **Move 2 — 首句直击痛点（The Hook）**
   - 第一句直接切入客户最紧迫的技术或业务目标，证明你完整读懂了需求。
   - **禁止**任何模板开场白。
3. **Move 3 — 精准量化背书（The Proof）**
   - 从 `config/profile.md` 中挑出 **1–2 个最对口**的真实项目与量化结果（切忌把整份简历贴上去）。
4. **Move 4 — 极简 2–3 步执行方案（The Action Plan）**
   - 给出针对该需求的 2–3 步具体技术落地思路（让客户一眼看出你“已经知道怎么干”）。
   - 若客户列了必答问题，在此处或紧随其后简洁逐条回应。
5. **Move 5 — 低阻力轻提问收尾（Low-Friction CTA）**
   - 结尾只提 **1 个具体且容易回答**的范围澄清问题（如现有技术栈版本、核心接口文档、目标上线时间或数据量级），自然引导客户回复开启对话。
   - 署名使用 `config/profile.md` 中的英文署名。

---

## 硬性禁令与自检清单（Lint Rules）

在输出最终英文提案前，必须逐项检查并修正以下问题：

- [ ] **篇幅控制**：建议 **110–160 英文词**，严格不超过 **900 字符**（除非用户明确要求写长版标书）。
- [ ] **禁止英文破折号**：全文严禁出现长破折号 `—` 或短破折号 `–`（数字区间用 `-`，句中停顿用逗号 `,`）。
- [ ] **禁止尖括号**：严禁出现 `<` 或 `>`（避免触发 Upwork/Freelancer HTML 拦截，统一用 `under` / `over` / `to` 替代）。
- [ ] **严禁 AI 高频套话黑名单**：
  - 开场套话：`Dear Hiring Manager`、`I hope this finds you well`、`I came across your posting`、`I am writing to apply`、`I'm excited to apply`
  - 空洞热词：`delve`、`tapestry`、`testament`、`synergy`、`cutting-edge`、`game-changer`、`passionate about`
- [ ] **平台合规底线**：严禁附带任何站外联系方式（邮箱、手机号、WhatsApp、Telegram、WeChat、Skype 等），避免触发平台封号风控。
- [ ] **同步代码层检查**：如需自动化校验，可复用项目中的 `src.ai.analyzer.sanitize_proposal_text()` 与 `lint_proposal_text()`。

---

## 标准输出格式

每次为用户撰写竞标提案时，按以下 4 个区块输出：

1. **项目评估与风险提示**（匹配度判断、核心痛点、识别到的暗号/必答问题、红旗风险）
2. **可直接复制提交的英文 Proposal**（放在纯文本代码块中，已通过全部 Lint 自检，无多余标注）
3. **中文策略对照**（简明解释开头切入点、背书选择与结尾提问的意图）
4. **报价与里程碑建议**（可选：根据项目复杂度与预算区间给出分阶段交付建议）
