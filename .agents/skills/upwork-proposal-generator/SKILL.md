---
name: upwork-proposal-generator
description: >-
  基于开源项目 bilaltahseen/upwork-proposal-generator 的竞标提案流水线规范。
  采用「需求合法性/匹配度门禁评估 → 画像具体项目指标取证 → Writer 撰写 + Judge 质量评审双闭环」机制，
  严格把关规则零违规与证据具体化。
---

# Upwork Proposal Generator Skill（门禁评估 + Writer/Judge 双审闭环）

> 来源方法论：`bilaltahseen/upwork-proposal-generator`（强调以真实项目证据驱动写作，并通过 Judge 评审环消除空泛套话与违规表达）。

## 执行流水线（Pipeline）

### Stage 1：需求合法性与匹配度门禁（Legitimacy & Fit Gate）
在撰写提案前，先对项目做客观尽调并在 `match_score` 与 `risk_flags` 中明确体现：
1. **需求清晰度**：交付物、技术栈与业务目标是否明确？是否存在严重需求模糊或范围无底洞？
2. **商业合理性**：预算与工作量是否匹配？已投标人数是否过度内卷？雇主付款是否已验证？
3. **红旗拦截**：若存在无偿试稿、明显诈骗信号、预算严重失衡或与个人核心栈不符，必须在 `risk_flags` 中直言不讳并相应压低 `match_score`。

### Stage 2：项目证据检索（Evidence-First Retrieval）
遵循 **“Thin knowledge = generic proposals（缺乏具体证据 = 模板废话）”** 原则：
1. 严格从 `config/profile.md` 中检索与本项目最相关的 **具体项目经验、技术组件与真实量化指标**（如延迟下降幅度、数据规模、并发量、交付周期等）。
2. 将证据与客户需求逐一映射：客户要什么 → 我做过什么相似系统 → 拿到过什么可验证结果。
3. 严禁凭空编造画像中不存在的项目或数据。

### Stage 3：Writer 撰写 + Judge 内部自审闭环（Writer-Judge Loop）
先在内部完成初稿撰写，再以严格评审官（Proposal Judge）视角逐项打分（满分 10 分，须达到 **overall >= 6 且 0 条硬规则违规** 后才输出最终 `proposal_en`）：

1. **Writer 结构规范**：
   - **开头**：若有防机器人暗号放第一行；否则极简称呼（`Hi,`），首句直接呼应客户最具体的业务/技术目标，不寒暄。
   - **证据段**：用 1–2 个与需求高度同构的真实过往项目与数据证明“我已经解决过同类问题”。
   - **执行方案**：给出 2–3 步清晰、可验收的落地步骤，并逐条回答客户在需求中提出的必答问题。
   - **收尾 CTA**：提出 1 个针对技术架构或范围边界的精准澄清问题，引导进入下一步对话。

2. **Judge 评审与重写检查项（任一不通过须在输出前自行重写修复）**：
   - **具体性**：是否直接引用了需求中的具体术语/场景，而不是套在任何单子上都能用的万能句？
   - **证据力**：是否有来自 `config/profile.md` 的真实指标或技术细节，且零夸大、零编造？
   - **去 AI 味**：是否彻底清除了 `delve`、`tapestry`、`synergy`、`cutting-edge`、`passionate about`、`I hope this finds you well`、`Dear Hiring Manager` 以及长短破折号（`—` / `–`）？
   - **合规性**：是否不含 `<`、`>` 字符，不含任何站外联系方式（邮箱/微信/WhatsApp/Telegram）？
   - **完整性**：是否逻辑连贯、自然收尾，绝不使用 `...` 截断或虎头蛇尾？

