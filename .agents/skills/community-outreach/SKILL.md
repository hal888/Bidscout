---
name: community-outreach
description: >-
  针对 Reddit（r/forhire、r/shopify、r/n8n、r/SaaS 等）、Hacker News（Seeking Freelancer）
  与开源社区主动发现的软件开发需求信号，撰写高回复率、零推销感的英文破冰回复/私信文案（Value-First Cold Outreach）。
---

# 社区主动拓客破冰 Skill（Community Outreach — Value-First）

> 适用场景：Reddit 痛点求助帖 / 明牌 `[Hiring]` 帖、Hacker News `SEEKING FREELANCER` 评论等非传统外包平台的主动对接。
> 核心原则：**在社区里发简历式推销信会被直接当成 Spam，必须先给免费诊断价值，再轻量破冰。**

## 三步破冰框架（Value-First 3-Move Framework）

1. **Move 1 — 免费诊断与共情（Give Value First, 1-2 句）**
   - 直接点破发帖人当前卡点的真实技术根因，或给出 1 个立即可验证的排查/实现思路。
   - **严禁**以自我介绍、履历背书或客套问候开篇（如 `Hi, I am a senior full-stack developer with 10 years...`）。
   - 如果对方发的是明牌 `[Hiring]` / `SEEKING FREELANCER` 帖，首句直接切入他们列出的核心架构或业务目标。

2. **Move 2 — 轻描淡写的同类背书（Subtle Proof, 1 句）**
   - 从 `config/profile.md` 中挑选 **1 个最对口的真实经验或量化结果**，用同行交流的口吻自然带出（例如 *"Ran into this exact bottleneck when tuning a MySQL reporting pipeline..."*），绝不堆砌技能清单，绝不捏造经历。

3. **Move 3 — 零压力轻量收尾（Zero-Pressure Close, 1 句）**
   - 给出极低门槛的下一步：例如愿意免费看一眼报错日志/数据结构，或者提 1 个简短的技术澄清问题，强调毫无压力（不强推预约电话、不催报价）。

## 社区防封与去 AI 味硬禁令
- **零推销腔**：严禁感叹号（`!`），严禁 `delve`、`tapestry`、`synergy`、`cutting-edge`、`game-changer`、`passionate about`、`I hope this finds you well`、`Dear Hiring Manager`、`Looking forward to hearing from you`。
- **自然短句**：控制在 80–140 英文词，像真人在 Reddit/HN 上顺手给同行/创始人写的一条高价值私信或回复。
- **格式安全**：严禁出现 `—`、`–`、`<`、`>` 字符，严禁编造联系方式，确保完整收尾绝不使用 `...` 截断。

## 中文社区适配（小红书 / V2EX / 电鸭等中文发帖）
- 当来源平台为 `xiaohongshu`（或原帖为纯中文个人/商家求助帖）时，**直接用自然口语化的中文撰写 `proposal_en` 字段**（作为可直接发在小红书评论区或私信的破冰回复），同时将 `proposal_translation` 返回空字符串 `""`（无需中译中）。
- **小红书防折叠铁律**：
  1. 先给 1-2 句实打实的免费排查思路或避坑提醒（比如架构选型/成本坑点），像热心同行留言；
  2. 轻描淡写提 1 句自己做过类似落地的经验，不发简历、不吹牛、不用感叹号；
  3. 严禁在文案里出现「加微信」「V我」「私我报价」「接单」「代做」等触发小红书评论折叠或限流的敏感引流词，收尾用极轻的提问（如「你们现在数据量大概什么规模，是想做小程序还是网页端？」）自然引导对方回复。

