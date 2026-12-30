<a id="top"></a>

# AI Delivery Spec

**把想法变成能交付的需求。换人能找到当初的决定，改版能看出哪一笔办错了。**

业务想把补件审批全部改成自动通过。一张单等了三天，时间可能都花在补材料上。另一张被退回的单子，材料齐了，登记信息却对不上。两张单的处理办法一样吗？

**装好后，试着问一句**

> $ai-delivery-spec 最近补件审批太慢，业务想全部自动通过。先帮我判断最值得查哪两张单，别先写方案。

产品把查明的原因和负责人答复留在原流程里。开发从这里看出何时放行、失败后保留什么。测试拿同一笔原单复核，改版时再查旧问题有没有回来。已定的小改直接改原处。

**怎样读检查结果？** 静态检查通过，只说明在本次提供的材料中没发现相应问题。比如 1,546 除以 3,220 或 3,218 都显示 48.0%。验收前还要从原单核对分母，再看页面实际用了哪个数。

**[一分钟开始](#install) · [看一份交接示例](#examples) · [改版怎么复核](examples/configuration-to-consumption.md#replay) · [English](#en)**

<a id="scenarios"></a>

## 从你正在做的事开始

只有一句想法、需求已经确定，或是修改现有产品，都可以直接开始。

| 你的任务 | 它怎样帮你 | 可以得到什么 |
|---|---|---|
| 判断需求值不值得做 | 核对真实问题，比较方案与投入 | 判断依据、方案取舍、待验证问题 |
| 把模糊需求挖清楚 | 用真实任务找出提议会办错的地方，按已答部分继续推演 | 清楚的范围、业务规则和未决项 |
| 让团队和 AI 准备开工 | 原型让人从入口一直点到下一人接手，规格在操作旁讲清权限、条件和例外 | [可操作原型](references/prototype.md)、按模块组织的 PRD 与验收条件 |
| 修改已有系统 | 核对影响范围，保留有效细节，同步修订 | 保留原决定的文档、原型及[返修只补缺口，用正常与错误样本复核](examples/configuration-to-consumption.md#carry) |
| 从需求和原型接手提测 | 先从原件定预期。在约定的测试环境核实真实结果，单靠演示无法判断并发、隔离和持久化 | [可执行用例、自动化测试、缺陷复现与修复回归](references/change-acceptance.md#test) |
| 评审或核对交付 | 从开发和测试视角冷读，从用户入口核对最终结果 | 具体差异、验证结果和剩余问题 |
| 看改动是否值得继续 | 对照原目标，检查范围、口径和其他可能原因 | [继续、调整或停止的建议与依据](examples/minimal-v5/README.md) |

<a id="install"></a>
<a id="zh"></a>

## 一分钟开始

安装 **5.6.0** 时，使用同一批次的 `ai-delivery-spec-5.6.0.zip` 与 `SHA256SUMS.txt`，核对 SHA-256 后可在独立环境导入。Windows 用 `Get-FileHash ./ai-delivery-spec-5.6.0.zip`，macOS/Linux 用 `shasum -a 256 ./ai-delivery-spec-5.6.0.zip`。已发布版本见 [GitHub Releases](https://github.com/franklinxkk/ai-delivery-spec/releases)。

**安装与调用**　解压后应能看到技能目录下的 `ai-delivery-spec/SKILL.md`。在支持点名的宿主里先试上面那句话。想用自然语言，再开一个会话说同样的事，查看宿主是否读取了这份文件。能在列表找到它，不保证每次都选中。

Codex 不要求每个项目都写 AGENTS.md。经常用而又漏选时，可在用户级 `~/.codex/AGENTS.md` 合并一句已有偏好。只想在一个项目使用就放在该项目。其他宿主沿用各自的技能设置。

> 处理需求澄清、功能小改、设计交接和验收时，先读一次 ai-delivery-spec 的 SKILL.md。纯翻译、排版及照定稿执行直接做。

此前使用 `complex-prd-handoff/` 的本地试用者可选兼容包，保持原调用名。两种包选一，私有模板继续放在安装目录外。

[![ClawHub: 3,752 downloads](https://img.shields.io/badge/ClawHub-3%2C752_downloads-2563eb)](https://clawhub.ai/franklinxkk/skills/ai-delivery-spec)
[![SkillHub: 4.9/5 for v5.5.6](https://img.shields.io/badge/SkillHub-4.9%2F5_%C2%B7_v5.5.6-15803d)](https://skillhub.cn/skills/user_12c92261/ai-delivery-spec)
[![License: MIT](https://img.shields.io/badge/License-MIT-64748b)](LICENSE)

<sub><a href="https://clawhub.ai/api/v1/skills/ai-delivery-spec">ClawHub 公开统计</a>（2026-12-28）累计下载 3,752，安装指标（installs）6。公开最新版为 5.5.8，统计不代表活跃用户或 5.6.0 使用量。SkillHub 对 5.5.6 的历史评测：4.9/5，评级「优秀」。</sub>

**第一次做产品也可以从一件小事开始。** 把同事的话原样发来，先看两种选择分别会影响谁。下面三句可在同一任务的不同时间使用。

```text
$ai-delivery-spec 客服说退件太慢，想全部自动通过。先帮我找出该问谁、哪一笔最值得看。
负责人确认只取消同一批次的重复登记。请在原模块写清识别方式和失败后的处理，无法判断的地方给我对照例子。
沿用这版需求继续开发。测试用两笔同批不同件和同件重复请求独立核对，反馈哪些结果已有证据。
```

**第一次负责测试**　把本轮需求和原型一起交给 AI。已有提测单和环境说明就一并给出。用例按团队表格或项目已有测试框架交付，也可生成[离线检索和复测对照页](examples/configuration-to-consumption.md#test-kit)。

```text
$ai-delivery-spec 这是本期需求和原型。帮我生成新人能照着跑的测试用例，在已授权的隔离环境自己备数据、试跑最关键的一笔，按实测修订。请另一位测试员从业务损失找漏，告诉我先跑哪些、还会漏什么。
已有授权的测试环境，沿用仓库工具实现并运行自动化。哪些真的走通，哪些受阻，给我可重放的记录。
这是失败的原单和新构建。指出哪一次操作开始有证据显示异常，哪一步还要补查。用原失败路径及受影响入口复测，保留两轮差异。
```

**需要复核时**　有分歧先让未见稿件的人从原件判断，再比稿。两个占比都是 48.0%，[分母也可能不同](examples/configuration-to-consumption.md#report)。可用[原件对账](examples/configuration-to-consumption.md#native)核对读数。

[按岗位接手](references/stages.md) · [从访谈到落地的例子](examples/minimal-v5/README.md) · [调用设置](https://developers.openai.com/codex/skills/)

**局部替换工具可选。** 对需复核版本的 UTF-8 文字稿，助手可用 [review_delta.py](scripts/review_delta.py) 按原件恢复文字并另存新文件。文档、原型及其他消费者仍需按影响核实。日常使用不需要用户维护清单或运行 Python。

<details>
<summary>供自动化使用的局部修订示例</summary>

在技能根目录执行第一条命令，得到稿件与原件的有序指纹。保留指纹，在 `edits` 数组中填写修改，例如 `{"old":"开关默认开启","new":"开关默认关闭，退出后不保留","quote":"开关默认关闭，退出后不保留。"}`。将整个对象保存为 UTF-8 的 `changes.json` 后执行第二条命令。

```text
python scripts/review_delta.py draft.md sources.txt
python scripts/review_delta.py draft.md sources.txt --edits changes.json --output revised.md
```

程序按原位置整批替换，任一指纹变化、摘录缺失、稿中原句不唯一或位置相交都不写文件。默认按完整原句复原，原稿已保留的后半句不用重复写。例如“允许重发。前提是已失败。”只恢复第一句会停下。程序只识别紧邻句首的部分明确条件，其他邻句变化仍会写出文件并在终端提示 REVIEW。交接前核对原件，尤其要看省略的上下文会不会改变结果。精简或意译可用 `--draft-only` 另存待复核稿，再核对决定权、上下文和例外。程序仅核对文字，不调用模型，不上传文件。
</details>

<a id="shortcuts"></a>

宿主已配置的 `/dig`、`/prd`、`/proto`、`/ads` 简写可以继续用。未配置时，直接说要判断需求、写需求文档、做原型或处理哪项任务。需要时可在任务说明中点名技能。

<a id="capabilities"></a>

## 它怎样帮你把需求做清楚

先拿一笔会让团队产生不同判断的业务核对。例如“按新价格结算”，一笔上月提交、本月完成的订单究竟收多少？让未见稿件的复核者先从签定原件推算，再比对交付稿。若执行人会算出不同结果，回到结算模块补明生效时点、适用对象和决定出处。原稿已经足够时，保留原稿。需要专业资料时，直接查[双态原型](references/prototype.md)、[团队模板](references/team-customization.md)、[行业知识](references/domains/domain-guide.md)。可选的[原件定位工具](references/stages.md#source-anchors)帮助复查改版后的引用。

![AI Delivery Spec 产品决策循环：判断价值、选择方案、明确需求、验证结果；变更与反馈回到受影响的环节](examples/requirements-workflow.png)

### 判断价值：找准要解决的问题

客户说“加个自动审批”，先弄清审批慢在哪里、影响谁、是否值得投入。依据不足时，可以先验证、缩小范围或暂缓，帮助产品把精力用在真正需要解决的问题上。

### 选择方案：把取舍摆清楚

结合现有系统和约束比较做法，讲清预期收益、代价与风险，帮助团队形成有依据的选择。关键决定由人掌握；已确认的信息继续沿用，真正影响方案的分歧才需要追问。

### 明确需求：让接手的人知道怎么做

把字段、计算、权限、动作、状态、异常和验收集中在各自模块。研发和 AI Coding Agent 能顺着用户任务理解业务，测试能据此编写用例；设计与业务人员可以操作原型确认交互，在页面或弹窗旁查看对应说明。[了解评审方式](references/review-workspace.md)

例如，一次“提交”要讲清何时算成功、失败后保留哪些输入、结果未知时怎样确认，减少开工后反复追问规则。

### 验证结果：用实际表现核对原来的决定

以原始目标和已确认规则为依据，核对成功、失败、无权限和重复提交等关键情况。文档与原型相互一致，还要检查它们是否一起理解错了；收到反馈后，修订受影响的需求与原型，并验证结果。能实际验证的就执行，未验证的如实说明。

<a id="examples"></a>
<a id="roles"></a>

## 看看团队能拿到什么

交给开发时，按用户或团队约定及接收需要选择规格、原型等产物，不自动成套增加附件；关键业务条件、验收、决定和演示替代物仍须清楚。机器交接清单、工程基线和评审工作台按需使用。示例请保留完整目录及相对资源。

| 交付示例 | 接手的人可以看到什么 |
|---|---|
| [一项筛选改动](examples/minimal-v5/requirement-card.md) | 产品和业务用一份简短需求卡确认规则与验收 |
| [工单模块 PRD](examples/medium-review-handoff/requirement.md) | 研发、测试按模块连续阅读角色、动作、状态与异常 |
| [纯产品态原型](examples/medium-review-handoff/product-prototype.html) | 只呈现工单列表与详情，两态加载同目录 ticket-model.js 共用处理器 |
| [可操作评审原型](examples/medium-review-handoff/review-prototype.html) | 下载示例目录后操作模拟业务，设计和评审人员就近查看功能说明 |
| [已有文档如何归并](examples/consolidate-existing-module.md) | 对照改前改后，保留独有条件，理顺实际处理器 |
| [机制取舍与实际消费](examples/configuration-to-consumption.md) | 机制取舍、配置实际生效和评审误报的脱敏案例；保留必要保障，区分操作量与已证明结果，复杂案例按需查看 |

<a id="customization"></a>

## 从零写一份完整 PRD

说“用这些决定和原型，从零写一份可以独立接手的完整 PRD”。有团队模板先用团队的，否则按[完整模板](references/templates/unified-requirement-prd-template.md)整理。开头讲清用户要办的事和交给谁，再按任务说明界面、选择、结果和恢复。能算的让人复算，能操作的让人照做。改版在原操作旁更新，新旧数据适用范围分清楚。

如需一份空白文档，可在技能目录运行 `python scripts/ai_delivery_spec_cli.py init-prd --project "项目目录"`。它只准备副本，实际写作需要业务原件。起草或转写时，可参照[中文成稿示例](references/specify.md#中文成稿)把口述要求写成操作、界面变化和业务结果。需要可直接填写的 Word 母版或正式稿，见[成品与截图](references/print.md)。

## 用你们自己的模板和设计规范

成稿优先沿用团队样式。没有母版时，可把[共用配置与组件编号样章](examples/reader-module.md)排成 Word 和供目检的 PDF。见[成品制作](references/print.md)。

提供团队现有 PRD 模板、组件规范或参考原型，说一句“本项目沿用这些资料”，就按你们已有的文档和交互习惯工作。需要以后复用时，由 Agent 在团队或项目目录记录引用；原件保存在 Skill 安装目录之外，升级后继续读取。[查看团队定制](references/team-customization.md)

内置交通、CRM、教育、OA、医疗、数据产品、AI 原生、媒体与知识管理资料，支持中文摘要、术语与别名检索；也可接入私有领域资料。[打开领域导览](references/domains/domain-guide.md)

<a id="faq"></a>

<details>
<summary><strong>常见问题与进阶入口</strong></summary>

- **一句话需求能用吗？** 能。先判断问题与关键未知，不要求先写 PRD。
- **已有文档需要重写吗？** 保留骨架和有效细节，按本次目标修订。
- **每次都要做原型、跑检查吗？** 按任务选择交付和验证，小改保持轻量。
- **怎样与 Coding Agent 配合？** 本 Skill 提供明确的业务规则、验收条件和变更依据；工程方案、编码、部署与生产验收由对应团队和工具承接。
- **检查 PASS 就能直接上线吗？** 不能。查看结果中的检查范围与未验证项，另做真实系统联调和业务验收。
- **遇到安装或检查问题？** 看[避坑与排错](references/troubleshooting.md)。
- **需要自动化工具或机器交接？** 看[工具与阶段](references/stages.md)、[上下文与交接](references/context.md)。
- **想了解版本改动？** 看 [CHANGELOG](CHANGELOG.md)。

</details>

<a id="en"></a>

<details>
<summary><strong>English — get started</strong></summary>

**Turn product decisions into requirements your team and AI can revisit and test.**

AI Delivery Spec helps you assess whether a need is worth pursuing, explore the business details, and turn decisions into requirements and interactive prototypes. Product teams can confirm the intent, developers and Coding Agents can implement the behavior, and testers can derive acceptance cases.

A passing static check covers only the supplied materials and checks performed. Confirm the business rules and verify the actual results separately.

Install the standard package under `ai-delivery-spec/` or keep the earlier invocation name using the compatibility build under `complex-prd-handoff/`. Use only one build. Try an explicit invocation, then check whether a fresh session reads the skill for a natural-language request. In Codex, a user-level preference is optional. There is no need to edit every project.

Start with one real transaction. Keep the owner's answer with the behavior it governs. An option in an unanswered question is still open. After a change, reuse earlier inputs, work out the new expected results from the decision, and try a different way the implementation could go wrong.

Start with an idea, confirmed requirements, an existing system or review feedback. Compare options, clarify questions that affect the decision, and check results against the original intent. People retain the key decisions, and small changes stay small.

For 5.6.0, verify ai-delivery-spec-5.6.0.zip against the matching SHA256SUMS.txt before importing it in a separate environment. See [Releases](https://github.com/franklinxkk/ai-delivery-spec/releases) for published builds.

```text
$ai-delivery-spec Support wants automatic approval for returns. Help me investigate the delay, clarify the decision and prepare one example that engineering and QA can both replay.
```

For confirmed work, ask it to update your team's PRD and prototype and verify the affected behavior. Keep your templates and design resources outside the skill; the Agent can record project references for reuse across conversations and upgrades.

If your host defines shortcuts such as `/ads`, `/dig`, `/prd` or `/proto`, you can keep using them. Otherwise, describe your task in plain language. Use the skill for discovery, design, change, implementation handoff and acceptance. Everyday use requires no YAML or Python.

For QA, give the agent the current release scope, requirements and prototype. Ask for executable cases, automated checks against an authorized target, and a replay of each failure on the fixed build. See the [test handoff](references/change-acceptance.md#test) and [offline comparison](examples/configuration-to-consumption.md#test-kit).

Browse the [requirement card](examples/minimal-v5/requirement-card.md), [modular PRD](examples/medium-review-handoff/requirement.md), and [interactive prototype](examples/medium-review-handoff/review-prototype.html). Engineering implementation, deployment and production acceptance remain with the relevant workflows.

</details>

<a id="community"></a>

## 一起减少“开工后补需求”

欢迎带着脱敏案例、预期与实际差异来[反馈问题](https://github.com/franklinxkk/ai-delivery-spec/issues)或[参与贡献](https://github.com/franklinxkk/ai-delivery-spec/blob/main/.github/CONTRIBUTING.md)。如果它帮到了你，欢迎 [Star ⭐](https://github.com/franklinxkk/ai-delivery-spec)。

已启用版本锁定的项目在采用本版时填写 `expected_skill_version: 5.6.0`，新检查点关联本次安装包的 SHA-256。旧检查点保留原验证记录。普通需求编写可以直接使用。

**5.6.0** · [MIT](LICENSE) · [返回顶部](#top)
