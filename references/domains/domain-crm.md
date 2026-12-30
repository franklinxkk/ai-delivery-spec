# Domain: CRM / Customer Response

Source authority and freshness metadata: `references/domains/domain-sources.yaml`.
Coverage and maturity: `references/domain-coverage.yaml`.

Use this file for CRM, sales pipeline, customer service, partner service, customer success, contract/payment follow-up, and product-feedback-loop scenarios.

## 中文导读

覆盖线索、客户、商机、合同、回款、服务工单与续约。重点检查对象转化、归属与协作、金额和状态的一致性，避免把签约、开票、回款及收入确认当成同一结果。

常用名称：客户管理、销售管理、CRM、客户关系、销售漏斗。以下中文提示是现有章节的阅读入口，不新增项目规则；需要详细依据时阅读对应原文和来源。

## Contents

- Domain Purpose
- First-Principles Domain Lens
- Vocabulary
- Aggregates and Entities
- Domain Events
- State Machines
- Metric / Indicator Governance
- AI Context Sources
- Content / Knowledge Assets
- Core Workflows
- Role Path Patterns
- UI / Mobile Patterns
- Policy / Privacy Constraints
- Domain Test Scenarios
- Cross-Domain Requirement Patterns
- Evaluation Profile
- Acceptance Checklist

> Use only the slices relevant to the project. State arrows and YAML/field lists below are design sketches, not executable schemas or a complete workflow. Instantiate the normal, exception and recovery paths, guards, data owner, permissions and version effects before handoff. A pattern does not override an authorized project decision or create a legal obligation. Where confidence is useful, declare its measurement and limits; do not invent a calibrated score from model self-report.

## Domain Purpose

- Business outcome: prevent missed opportunities, delayed customer responses, unresolved issues, and invisible product feedback.
- Primary users: boss/sponsor, sales, customer service, product/R&D, finance, partner/channel manager.
- Sensitive areas: customer contacts, contract amount, payment, customer complaints, partner relationship.
- AI may optimize: lead classification, ticket routing, customer summary, follow-up suggestion, churn/renewal hint.
- AI must not decide automatically: contract approval, payment confirmation, customer punishment, final sales commitment.
- Capability scope may include marketing lead acquisition, SFA pipeline,
  Customer 360, CPQ/quotation, contract/payment, service tickets, customer
  success/renewal, partner/channel operations, and product-feedback loops.
- Identify authoritative objects and module/action ownership across the in-scope lifecycle in the existing specification. Use Product Truth only when a machine consumer needs it.
- Define shared fields once and reference them; reuse existing IDs rather than requiring a new field dictionary. Views explain only relevant scenario, state, permission and exception differences.

### Current Baseline and Change Watch

本次重点核对日期为 2026-12-20。各来源的核对范围及日期见 `domain-sources.yaml`。下列交付示例用假设数据演示可选规则，实际取舍回填项目原稿。

| Evidence class | Current signal | Requirement effect |
|---|---|---|
| design_guidance | `KS-CRM-COMPLAINT-10002` | ISO 10002:2018 可参考组织内部处理客诉与改进的做法。外部争议解决、雇佣争议不在该指南范围，具体时限另找依据。 |
| product_pattern | `KS-CRM-D365-QUALIFY`、`KS-CRM-HUBSPOT-MERGE` | Dynamics 365 Sales 允许线索已合格但没建商机，启用相关配置还可建多个商机。HubSpot 合并同类记录会汇合活动和关联，不能直接拆回。先问清是复用客户、合并记录，还是同客新增需求。 |
| product_pattern | `KS-CRM-D365-CASES` | Dynamics 365 Customer Service 可按配置等子单全部解决后再关父单，或由父单带动子单解决。确认后还可能取消未结活动，需先判断仍欠客户哪些承诺。 |
| product_pattern | `KS-CRM-SALESFORCE-CONTACT-CENTER-2026`、`KS-CRM-HUBSPOT-SMART-CRM` | 客户上下文与转人工可作设计参照。用本租户核查坐席实际可见内容、接单责任和超时后去向。Salesforce 公告的美加附加产品范围不代表其他地区可用。 |
| product_pattern | `KS-CRM-MICROSOFT-ACTION-2026` | 2026 年第一波发布计划已归档。实际能力查对应产品帮助、版本和租户设置。 |

### AI Transformation Horizon

| Axis | From -> toward | Non-negotiable product guard |
|---|---|---|
| CRM role | passive system of record -> customer/revenue/service system of action | every AI action resolves to a customer object, lifecycle state, owner, deadline and observable result |
| context | scattered notes -> permissioned longitudinal customer memory | distinguish recorded facts, inferred intent, stale data and external signals; preserve source links |
| execution | next-best-action text -> bounded research, follow-up drafting, routing, renewal/service playbooks and exception escalation | binding financial, contract and customer-right decisions retain accountable authority; routine reversible actions may follow explicitly authorized automation rules |
| learning loop | activity count -> conversion, response, retention, service resolution and override evidence | do not optimize spammy outreach or hide agent failure behind generated activity |

## First-Principles Domain Lens

First-Principles CRM Product Logic: CRM product judgment starts from customer
operating response, not from a list of tables or fashionable AI features.

| Lens | CRM Question | Acceptance Signal |
|---|---|---|
| Revenue lifecycle | Which customer or opportunity state moves toward signed revenue, renewal, or explicit loss? | lead/opportunity/customer/contract state changes and owner are traceable |
| Response accountability | Who must respond, by when, and what closes the response? | SLA task, owner, close guard, and audit are explicit |
| Customer truth | Which module is the source of truth for customer, contact, contract, ticket, and follow-up facts? | Customer 360 can explain every aggregate with source links |
| Exception closure | Which stuck, overdue, rejected, lost, or escalated case must be visible to a manager? | alert/response task links to the business object and real closure action |
| Boundary of automation | Which sales, finance, service, or roadmap actions cannot be automatic? | identify required human gates for financial/contract commitments and disputed closure; state separately which routine actions may be automated |
| Domain breadth | Which CRM family is in scope: SFA, service, customer success, CPQ, campaign, channel, data/BI, AI assistant? | included/deferred modules and external systems are explicit |

## Vocabulary

| Term | Meaning | Source of Truth |
|---|---|---|
| Lead | potential customer/opportunity signal | CRM |
| Opportunity | qualified sales chance with stage/value | CRM |
| Customer 360 | customer profile, contacts, interactions, contracts, tickets | CRM |
| Ticket | customer issue or request requiring handling | service module |
| ResponseTask | SLA-driven reminder/escalation task | workflow module |
| Partner | channel/agent who introduces or serves customers | partner module |
| Campaign | marketing activity, channel, audience, and conversion source | marketing module |
| Quote / CPQ | product/package/discount proposal before contract | quotation module |
| Renewal / Churn Risk | customer success lifecycle signal | customer success module |
| Demand | product request created from service or sales feedback | product/R&D module |

## Aggregates and Entities

**中文阅读提示**

**客户去重**（重复客户、合并客户、deduplication、dedupe、customer deduplication、customer dedupe、customer dedup、dedup）：合并客户前确定身份依据与关联数据归属，名称相同不等于同一客户。

| Aggregate | Owns | Key States | Notes |
|---|---|---|---|
| Lead | source, owner, first response, qualification | new / assigned / contacted / qualified / converted / invalid |
| Opportunity | stage, value, owner, next action | qualified / proposal / poc / negotiation / won / lost |
| Customer | profile, contacts, tags, owner, lifecycle | prospect / active / at_risk / churned |
| Contract | amount, payment plan, linked invoices | draft / signed | track payment and overdue balances separately, a partially paid contract can also be overdue |
| Ticket | type, owner, SLA, result | new / assigned / processing / pending_customer / escalated / closed |
| ResponseTask | object ref, SLA, owner, priority | pending / responded / overdue / escalated / closed |
| Campaign | audience, channel, cost, leads, conversion | draft / active / completed / archived |
| Quote | product package, price, discount, approval | draft / submitted / approved / rejected / expired |
| RenewalPlan | account, renewal date, risk, owner, actions | planned / at_risk / negotiating / renewed / churned |
| Demand | source ticket/customer, value, review, roadmap link | new / reviewed / scheduled / released / rejected |

## Domain Events

**线索分配**（`LeadAssigned`）记录线索的归属人、分配人和分配时间。

```yaml
events:
  LeadAssigned:
    payload: { lead_id, owner_id, assigned_by, assigned_at }
  LeadFirstResponded:
    payload: { lead_id, response_time, followup_id }
  OpportunityWon:
    payload: { opportunity_id, customer_id, contract_id, amount }
  TicketCreated:
    payload: { ticket_id, customer_id, type, creator_id }
  TicketEscalated:
    payload: { ticket_id, reason, owner_role, response_task_id }
  PaymentRegistered:
    payload: { contract_id, payment_id, amount, operator_id }
  RenewalRiskDetected:
    payload: { customer_id, risk_level, evidence_refs, owner_id }
  DemandCreatedFromTicket:
    payload: { demand_id, ticket_id, customer_id, creator_id }
  QuoteApproved:
    payload: { quote_id, opportunity_id, approver_id, approved_at }
```

## State Machines

**中文阅读提示**

**商机阶段**（商机、销售阶段、赢单、丢单、opportunity、pipeline）：阶段变化要说明允许者、必要条件和结果；概率不是已经实现的收入。

```text
Lead: new -> assigned -> contacted -> qualified | invalid
Lead: qualified -> converted (where conversion is a separate step)
Opportunity: qualified -> proposal -> poc -> negotiation -> won | lost
Ticket: new -> assigned -> processing -> pending_customer -> closed
Ticket: processing | pending_customer -> escalated -> processing
ResponseTask: pending -> responded -> closed
ResponseTask: pending -> overdue -> escalated -> closed
Quote: draft -> submitted -> approved | rejected | expired
RenewalPlan: planned -> at_risk -> negotiating -> renewed | churned
Demand: new -> reviewed -> scheduled -> released | rejected
```

## Metric / Indicator Governance

**中文阅读提示**

**客户续约**（续费、流失、续签、renewal、churn）：明确到期范围、续约窗口、客户去重与合同金额，不把活跃等同续约。

**合同回款**（应收、收款、回款核销、payment、collection）：合同额、已收款、应收余额与收入分别计算，退款和撤销需回到原交易核对。

| Metric | Caliber | Source | Owner |
|---|---|---|---|
| first_response_timeout_count | high-intent leads not responded within SLA | Lead + ResponseTask | sales ops |
| overdue_ticket_count | tickets beyond SLA | Ticket | service manager |
| stalled_opportunity_count | opportunities with no update beyond threshold | Opportunity | sales manager |
| partner_feedback_delay | partner leads without feedback | Partner + Lead | channel manager |
| campaign_conversion_rate | qualified leads / campaign leads by channel and period | Campaign + Lead | marketing ops |
| win_rate_by_stage | won opportunities / stage-entered opportunities | Opportunity | sales ops |
| payment_overdue_amount | unpaid amount past payment-plan date | Contract + Payment | finance |
| renewal_risk_count | active customers with renewal risk above threshold | Customer + RenewalPlan | customer success |
| ticket_to_demand_rate | product-related tickets converted to demands | Ticket + Demand | product ops |

## AI Context Sources

| Context | Source | Freshness | Permission Scope |
|---|---|---|---|
| lead source and text | CRM lead records | real-time | assigned org/role |
| customer interactions | followup/ticket records | real-time | customer owner + authorized roles |
| contract/payment | finance module | real-time | masked by role |
| product issue history | ticket/demand module | daily/real-time | service/product roles |
| marketing and channel source | campaign/partner platform | daily/real-time | marketing/channel roles |
| quote/discount history | quotation/contract module | real-time | sales manager/finance/legal scope |
| renewal and usage signals | customer success/product telemetry | daily | customer owner + CS role |

## Content / Knowledge Assets

| Asset | Minimum Metadata | Governance |
|---|---|---|
| sales playbook | stage, target customer, owner, version | approved by sales leadership |
| response/SLA policy | object type, priority, deadline, escalation | versioned and auditable |
| product FAQ/solution | product/version, audience, effective date | product review before publishing |
| contract/payment policy | contract type, approval role, financial boundary | finance/legal authority |
| service templates | ticket type, response text, attachment requirements | service owner and revision history |
| sales stage playbook | stage, exit criteria, required evidence, next action | sales leadership review |
| quote/discount policy | product package, discount boundary, approval role | finance/legal authority |
| renewal/churn playbook | risk signal, intervention action, owner, cadence | customer success owner |

## Core Workflows

**中文阅读提示**

**客户工单**（售后、客诉、投诉、服务单、ticket、complaint）：服务请求从受理到分派、解决、关闭应有责任人与可核验结果。

**销售线索**（线索、潜客、潜在客户、lead）：说明线索如何分配、去重、转为客户或商机，失败与重复转化不能制造重复对象。

### 同一个客户两次询价，漏掉了哪一单

**先追一笔。** 销售说“**重复线索**太多，按手机合并”。找出最近一次重复联系和一次漏跟进，请销售与运营分别判断。共享总机可能属于不同客户，同一客户也可能有两项采购。若只是同一询价重复导入，先查来源单号和导入结果，避免动客户主档。

**把决定交给下游。** 假设团队确认同渠道同询价单号只受理一次，客户由已核实的客户编号识别，每份独立需求建一个商机。销售从线索池打开甲客户询价 A，确认合格并关联原客户，建立商机。重复导入 A 后重开客户详情，客户仍为一个，商机和跟进任务各一条。只换成同客独立采购 B，再办一笔，原负责人可查到两项商机、两项任务。换成同号电话但客户身份待核的询价，留给负责人核实，不并入甲的记录。

**验证部分成功。** B 已合格且客户关联成功，商机创建回执却丢失。先查原询价是否已有对应商机，查到就补齐关联和缺失的任务，明确失败再重试该步。结果未明时保留销售跟进责任，不把 B 算作已建商机。恢复后核对线索池、客户详情和漏斗，不能用客户数替代转化笔数。

**比较改前改后。** 固定渠道、入池期长度和观察时长，从原始询价抽取同类样本，由运营独立辨认需求。按应跟进的独立需求算漏跟进率，同期单列重复联系及误合并数。重复联系变少却漏掉 B 时，收窄自动去重范围。若尚无基线，先回查历史样本。

**常用流程与交接结果**

| Workflow | Trigger | End State |
|---|---|---|
| lead response | lead imported/created | contacted or invalid |
| opportunity conversion | lead qualified | opportunity won/lost |
| customer issue handling | customer feedback | ticket closed under service rules, linked demand tracked separately |
| product feedback loop | repeated tickets | demand evaluated/scheduled |
| partner service | partner introduces lead | feedback sent to partner |
| marketing-to-sales handoff | campaign lead qualified | lead assigned and SLA tracked |
| quote-to-contract | opportunity price proposal approved | contract draft or signed |
| renewal/churn intervention | renewal risk signal appears | renewal plan closed as renewed/churned |

## Role Path Patterns

**中文阅读提示**

**客户归属**（客户负责人、客户池、公海池、customer ownership、account hierarchy）：客户负责人、共享协作与可见范围分别定义，转交后核对旧负责人权限。

| Role | Entry | Core Actions | Forbidden Actions | Exit |
|---|---|---|---|---|
| boss | dashboard | inspect exception, assign owner, view closure | edit raw financial records | exception reduced |
| sales | my leads/customers | respond, follow up, convert, create ticket | view other sales sensitive data | next action recorded |
| customer service | service queue | create ticket, assign, follow, close | confirm payment | ticket closure |
| product/R&D | ticket/demand queue | accept, resolve, adopt demand | change contract/payment | demand roadmap |
| finance | contract/payment | register payment, view overdue | edit customer issue | payment updated |
| marketing ops | campaign dashboard | import leads, inspect conversion | change opportunity stage | leads handed off |
| customer success | customer success workspace | inspect health, plan renewal, create task | approve discount/payment | renewal outcome |
| channel manager | partner workspace | manage partner leads, feedback, settlement evidence | see unrelated partner data | partner SLA closed |

## UI / Mobile Patterns

- dashboard: exception metrics with drilldown;
- response center: SLA task queue;
- customer 360: contacts, followups, opportunities, contracts, tickets;
- customer success workspace: health, usage, renewal, churn risk, intervention tasks;
- campaign and channel views: lead source, conversion funnel, attribution, partner feedback;
- quote/contract/payment flow: quote approval, contract state, payment plan, overdue follow-up;
- mobile sales: customer lookup, followup, ticket submission, weak-network draft;
- boss path: exception -> object detail -> owner action -> status verification.
- Product Truth view examples:
  - `M01-V01`: boss operating cockpit / exception dashboard;
  - `M02-V01`: lead pool and lead response queue;
  - `M03-V01`: opportunity pipeline;
  - `M04-V01`: customer 360;
  - `M05-V01`: ticket and demand loop;
  - `M06-V01`: contract/payment follow-up;
  - `M02-V01-mobile`: sales mobile lead/customer follow-up when the mobile path
    has distinct navigation, permission, or offline behavior.
- Implementation handoff follows the approved source and its examples. Use existing links to affected views and tests.

## Policy / Privacy Constraints

- customer contacts and contract amounts are masked by role;
- export requires audit;
- cross-tenant/customer access requires explicit authorization;
- AI suggestions show sources and uncertainty; a confidence number requires a declared basis.
- AI cannot invent payment confirmation, approve binding contract/discount commitments, alter confirmed financial amounts or publish roadmap promises without accountable authorization and required human approval.
- Routine classification, routing or undisputed consultation closure may be automated when the project explicitly authorizes the trigger, evidence, exception and reopen path. Reading a message is not confirmation of resolution; disputed/rights-affecting closure stays with the responsible role. Risk prediction is not an authoritative churn decision.

## Domain Test Scenarios

| Scenario | Role | Preconditions | Steps | Expected Domain Result |
|---|---|---|---|---|
| high-intent lead not responded | boss/sales | lead overdue | assign -> first respond | LeadFirstResponded, ResponseTask closed |
| customer rejects ticket result | customer service | ticket pending_customer | escalate | TicketEscalated, urgent ResponseTask created |
| sales mobile weak network followup | sales | customer visible | write followup offline | draft preserved, no data loss |
| partner lead feedback | channel manager | partner lead converted | send feedback | PartnerFeedbackRecorded |
| quote approval boundary | sales manager/finance | quote exceeds discount threshold | submit -> review -> approve/reject | QuoteApproved or rejection audit |
| renewal risk intervention | customer success | customer is at_risk | create plan -> follow up -> close | RenewalPlan ends renewed/churned |
| ticket to demand loop | service/product | repeated product issue | convert ticket to demand | DemandCreatedFromTicket traceable |
| lead to collected revenue | sales/finance | qualified lead exists | convert -> win opportunity -> sign contract -> invoice -> register payment | lead, opportunity, customer, contract, invoice, and payment retain source IDs, state owners, permissions, and audit |

## Cross-Domain Requirement Patterns

- `PAT-CROSS-MODULE-CONVERSION-001`: ticket→demand, lead→opportunity/customer and opportunity→contract preserve stable source/target references and a reachable next owner action.
- `PAT-PERMISSION-001`: navigation visibility, object permission, row scope and field masking are separate contracts; a visible menu never expands data access.
- `PAT-VERSION-COMPATIBILITY-001`: sales stages, SLA, quote policy and approval configuration preserve in-flight and historical interpretation.
- `PAT-METRIC-CALIBER-001`: funnel, win rate, response SLA, revenue and collection metrics share one state, time and dedup caliber across cockpit/export/API.

## Evaluation Profile

Domain knowledge is not execution evidence. Register coverage and maturity in
`references/domain-coverage.yaml`; keep behavioral scenarios and run evidence
outside this knowledge file.

Before raising maturity, independently evaluate:

- one primary happy path;
- one validation or exception path;
- one permission/privacy path;
- one lifecycle transition;
- one coding-agent no-guess handoff path;
- applicable migration, integration-failure, AI, and high-risk human-gate paths.

Record executor, input, environment, timestamp, result, and evidence location.
Mocked matrices and simulated reviewers cannot satisfy expert review or audit.

## Acceptance Checklist

- [ ] Lead, opportunity, customer, ticket, contract/payment, response task states are defined.
- [ ] Marketing/campaign, quote/CPQ, renewal/customer success, partner/channel,
      and product-demand loops are included or explicitly out of scope.
- [ ] Every SLA exception has owner, action, and closure rule.
- [ ] Customer 360 shows business data, not only metadata.
- [ ] Role/data isolation is explicit.
- [ ] AI execution follows explicit authorization; required human gates and routine automation exceptions are distinguishable.
- [ ] Shared objects, state owners, actions, events, permissions and flows have one authoritative definition; Product Truth is optional unless a consumer requires it.
- [ ] Shared field definitions are referenced without conflicting copies.
- [ ] The receiving owner can verify the intended customer, tasks, linked records and final counts from the same example.
