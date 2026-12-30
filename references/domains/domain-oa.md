# Domain: OA / Collaborative Office

Source authority and freshness metadata: `references/domains/domain-sources.yaml`.
Coverage and maturity: `references/domain-coverage.yaml`.

Use this file for OA, collaborative office, employee workspace, workflow
automation, official document, meeting, task, portal, knowledge, e-signature,
and enterprise intelligent office scenarios.

This is a replaceable domain module. Public protocol files must stay
domain-neutral.

## 中文导读

覆盖组织权限、待办审批、公文、会议、任务督办、知识与电子签章。重点是工作对象、责任交接和正式结果，区分通知、审批、发文、签署及归档。

常用名称：办公、协同办公、OA、办公自动化、组织管理、政务办公。以下中文提示是现有章节的阅读入口，不新增项目规则；需要详细依据时阅读对应原文和来源。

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

- Business outcome: make work items, approvals, documents, meetings, tasks,
  knowledge, service requests, and management decisions traceable, timely, and
  closable across organization boundaries.
- Primary users: employee, department manager, executive, secretary/office
  clerk, workflow administrator, document officer, meeting organizer, HR,
  finance, legal, IT/helpdesk, system administrator, auditor, and AI office
  assistant user.
- Regulated or sensitive areas: official documents, approval opinions,
  contracts, finance reimbursement, personnel and performance data, meeting
  minutes, seal/signature records, organization permissions, audit logs,
  exported files, watermarks, and AI conversation context.
- AI may optimize: task summarization, meeting minutes, document drafting,
  knowledge Q&A, smart search, workflow routing suggestion, deadline
  supervision, report insight, policy explanation, service triage, and office
  assistant actions that remain human-confirmed.
- AI must not decide automatically: final approval/rejection, official document
  issuance, contract signing, seal/e-signature application, payment approval,
  personnel decision, performance result, deletion/destruction of records, or
  cross-org data access.
- Capability scope may include IM/portal, unified todo, workflow approval,
  official document, meeting, calendar, task/supervision, knowledge, cloud docs,
  low-code forms, data/reporting, helpdesk, HR/expense/legal integrations,
  mobile office, e-signature, and AI office assistant.
- Keep object, field and action meaning consistent across modules, roles and
  todo -> workflow -> document -> archive lifecycles. Reuse the existing
  specification and stable identifiers; use Product Truth or machine field IDs
  only when an actual consumer or authorized governance workflow needs them.
  Multiple modules or surfaces alone do not require a new machine artifact.

### Current Baseline and Change Watch

本次重点核对日期为 2026-12-20。各来源的核对范围及日期见 `domain-sources.yaml`。下列交付示例用假设数据演示可选规则，实际取舍回填项目原稿。

| Evidence class | Current signal | Requirement effect |
|---|---|---|
| binding_baseline | `KS-OA-ESIGN`、`KS-OA-ESEAL-2025`、`KS-OA-OFFICIAL-DOC`、`KS-OA-EARCHIVE-2024` | 先确认文书类型、用印场景和接收机构。签发、核发、归档与移交分别核对证据，见下方电子签章。 |
| design_guidance | `KS-OA-ARCHIVE-PLAN-2026`、`KS-OA-ARCHIVE-39362` | 中办、国办印发的《全国档案事业发展“十五五”规划》给出发展方向。GB/T 39362—2020 是现行推荐性标准，核实项目采纳范围后再据原文写验收。 |
| product_pattern | `KS-OA-POWER-AUTOMATE-APPROVAL` | Power Automate 的“全员同意”遇一人拒绝即拒绝，“首人响应”则按第一份同意或拒绝结束。问清本单位“或签”遇到首人拒绝时是否继续。 |
| product_pattern | existing OA vendor and open-component evidence | learn object-centric low-code work, automation, AI assistance and collaborative views; vendor capability is not outcome or open-core proof |
| change_watch | `KS-OA-ARCHIVE-STANDARD-GUIDE-2026` names single-copy archives, long-term preservation, data governance and AI topics | create a re-verification item for future standards; a project guide or consultation is not a final standard and cannot block delivery by itself |

For archival meeting recordings or other audiovisual archives, consult `KS-MEDIA-ARCHIVE-ASR-110-2026` and the media-knowledge module. Its recommended status and archive-specific scope do not make every office transcription feature a statutory requirement; obtain the selected text before defining detailed acceptance.

### AI Transformation Horizon

Durable judgment: AI office is becoming the organization's **system of action**; OA does not disappear. It becomes the permission, transaction, evidence and archive control plane that makes agent action trustworthy.

| Axis | From -> toward | Product implication |
|---|---|---|
| entry | menu/search/form-first -> intent entry plus artifact canvas and exception inbox | deterministic menus/forms remain for discoverability, bulk work and high-risk confirmation |
| work unit | chat answer -> inspectable task plan, tool execution and accepted deliverable | every step exposes object, source, actor, tool, state, result and recovery |
| context | document/IM silos -> permissioned business context and durable organizational memory | inherit source ACL, freshness, confidentiality, retention and citation rules before retrieval |
| execution | fixed workflow only -> bounded agents over workflow/document/meeting/data tools | workflow engine remains the transaction guard; agents may propose/route/execute only within declared side effects |
| organization | one assistant -> role experts, reusable skills and multi-agent teams | identity, registry, owner, version, evaluation, cost and retirement are first-class assets |
| runtime | foreground session -> local/cloud managed runtimes for long tasks and event triggers | sandbox, secret isolation, checkpoints, trace, cancellation, retry and human takeover are required |
| business model | OA seats/modules -> seats + governed compute + skill/connector ecosystem + measurable work outcomes | avoid lock-in by keeping portable work objects, APIs/protocols, evidence and export/exit paths |

`KS-OA-WORKBUDDY-WMA-2026`, `KS-OA-QWEN-WORK-2026` and `KS-OA-FEISHU-DOUBAO-2026` support this product-pattern direction. 腾讯云 12 月 17 日的说明仍标明 WMA 控制台公测，免费开通后可能产生模型积分消耗和会话运行费用。千问办公区分桌面本地文件、网页及钉钉入口。飞书介绍会议纪要和表格字段等场景。试用时核查本租户授权、产生的费用与工作结果。纪要列出责任人之后，另查其是否收到并能处理任务。

## First-Principles Domain Lens

OA product judgment starts from accountable work closure, not from a catalog of
forms, portals, or chat features.

| Lens | OA Question | Acceptance Signal |
|---|---|---|
| Work object | Which work item, approval, document, meeting, task, service request, or knowledge artifact changes? | object owner, source module, state, and audit are explicit |
| Accountability | Who must respond, by when, with what evidence, and what closes the work? | todo SLA, handler, decision, opinion/evidence, and close guard are testable |
| Document authority | Which artifact is the source of truth for content, version, opinion, seal/signature, and archive? | document_authority order is stated before build |
| Workflow physics | Which state transition proves real handling rather than notification-only movement? | node action, state change, event, and audit are aligned |
| Permission scope | Which org, role, field, document level, or temporary delegation allows access? | org_permission_scope blocks horizontal and vertical overreach |
| Human gate | Which high-impact office actions must remain human-accountable? | workflow_human_gate protects approval, issue, seal, payment, HR, and archive decisions |
| AI boundary | Which AI output is draft, suggestion, retrieval, or action proposal? | ai_office_assistant_boundary states citation, confidence, forbidden write, and fallback |
| Test evidence | Which happy, rejection, timeout, weak-network, permission, duplicate, and dependency-failure paths prove closure? | QA can convert state and role paths into AC/test cases |

## Vocabulary

| Term | Meaning | Source of Truth |
|---|---|---|
| OA / Collaborative Office | enterprise collaboration suite for workflow, documents, meetings, tasks, portal, and knowledge | OA platform |
| Unified Todo | cross-module work queue for approvals, documents, tasks, service requests, and reminders | todo center |
| Workflow Instance | running approval/handling process created from a workflow definition | workflow engine |
| Workflow Node | step with handler, action set, timeout, condition, and audit | workflow engine |
| Official Document | formal received/issued/report document with number, template, opinion, seal, and archive rules | document module |
| Circulation / Notification | non-decision routing for reading, copying, or informing | workflow/document module |
| Countersign | parallel or sequential multi-person approval with configured pass rule | workflow engine |
| Supervision Task | management task that tracks deadline, progress, reminder, escalation, and closure | task/supervision module |
| Meeting Resolution | meeting decision item that must be assigned, tracked, and closed | meeting module |
| Knowledge Asset | policy, SOP, FAQ, wiki, document, or historical case used for search/Q&A | knowledge module |
| Cloud Document | collaborative document, sheet, base/table, or page with version and comments | document/collaboration module |
| E-Signature / Seal | certificate, seal, signing action, timestamp, and verification record | e-signature service |
| Helpdesk Ticket | internal IT/HR/admin/legal/finance service request | service desk module |
| Low-Code App | form, workflow, report, automation, and permission app built by configuration | low-code platform |
| AI Office Assistant | AI feature that summarizes, drafts, searches, routes, or proposes actions | AI assistant platform |

## Aggregates and Entities

| Aggregate | Owns | Key States | Notes |
|---|---|---|---|
| WorkItem | object ref, title, owner, priority, deadline, source | pending / read / processing / overdue / closed / cancelled | normalized todo/task abstraction |
| WorkflowDefinition | nodes, conditions, handlers, version, form binding | draft / published / deprecated | published version is immutable for running instances |
| WorkflowInstance | form data, current node, opinions, attachments, audit | draft / running / returned / rejected / completed / terminated | source of approval state |
| WorkflowNode | handler, action, timeout, delegation, pass rule | pending / processed / timeout / transferred / skipped | node state drives buttons |
| OfficialDocument | doc number, title,正文/body, template, level, seal, archive | draft / reviewing / issued / distributed / archived / withdrawn | document_authority required |
| Meeting | agenda, room/link, participants, minutes, resolutions | draft / scheduled / in_progress / minutes_pending / closed / cancelled | resolution tasks must be traceable |
| SupervisionTask | source object, target org/user, deadline, reminders, evidence | created / executing / overdue / escalated / completed / closed | management accountability |
| KnowledgeAsset | content, category, tags, version, permission, index | draft / published / updated / deprecated / archived | AI Q&A cites asset version |
| CloudDocument | content, collaborators, comments, versions, permission | draft / collaborating / published / archived | real-time collaboration surface |
| HelpdeskTicket | requester, category, SLA, assignee, solution | new / assigned / processing / pending_user / resolved / closed | internal service request |
| ESignatureRecord | certificate, seal, signer, file hash, timestamp | pending / signed / revoked / expired / failed | high-risk audit entity |
| OrganizationUnit | hierarchy, leader, scope, status | active / merged / disabled / archived | permission backbone |
| RolePermission | menu, action, data, field, delegation | active / suspended / deprecated | access must be auditable |
| AIConversation | prompt, source refs, output, confidence, user decision | generated / shown / accepted / modified / rejected / suppressed | no consequential write without gate |

## Domain Events

```yaml
events:
  TodoCreated:
    payload: { todo_id, object_type, object_id, handler_id, deadline, source_module }
  WorkflowSubmitted:
    payload: { instance_id, definition_id, submitter_id, submitted_at }
  WorkflowNodeCompleted:
    payload: { instance_id, node_id, handler_id, action, opinion, completed_at }
  WorkflowReturned:
    payload: { instance_id, node_id, handler_id, return_to_node, reason, returned_at }
  WorkflowCompleted:
    payload: { instance_id, final_state, duration, completed_at }
  OfficialDocumentIssued:
    payload: { doc_id, doc_number, issuer_id, issue_time, distribution_scope }
  OfficialDocumentArchived:
    payload: { doc_id, archive_id, archive_user_id, archived_at }
  MeetingMinutesPublished:
    payload: { meeting_id, minutes_id, publisher_id, resolution_count, published_at }
  SupervisionTaskEscalated:
    payload: { task_id, reason, escalated_to, escalated_at }
  HelpdeskTicketResolved:
    payload: { ticket_id, resolver_id, solution_ref, resolved_at }
  ESignatureApplied:
    payload: { signature_id, object_type, object_id, signer_id, file_hash, signed_at }
  KnowledgeAssetIndexed:
    payload: { asset_id, index_version, indexed_at }
  AIOfficeSuggestionReviewed:
    payload: { ai_record_id, reviewer_id, decision, reason, reviewed_at }
```

## State Machines

**中文阅读提示**

**审批流转**（审批、会签、或签、加签、退回、approval、workflow）：节点处理者、允许动作、条件和流转结果需一致；通知到达不等于审批完成。

```text
WorkItem: pending -> read -> processing -> closed
WorkItem: pending | processing -> overdue -> escalated -> closed

WorkflowInstance: draft -> running -> completed
WorkflowInstance: running -> returned -> running
WorkflowInstance: running -> rejected | terminated

WorkflowNode: pending -> processed
WorkflowNode: pending -> timeout -> processed | transferred | escalated

OfficialDocument: draft -> reviewing -> issued -> distributed -> archived
OfficialDocument: issued | distributed -> withdrawn

Meeting: draft -> scheduled -> in_progress -> minutes_pending -> closed
Meeting: scheduled -> cancelled

SupervisionTask: created -> executing -> completed -> closed
SupervisionTask: executing -> overdue -> escalated -> completed

HelpdeskTicket: new -> assigned -> processing -> resolved -> closed
HelpdeskTicket: processing -> pending_user -> processing

KnowledgeAsset: draft -> published -> updated -> deprecated -> archived
AIRecommendation: generated -> shown -> accepted | modified | rejected
AIRecommendation: generated -> suppressed_low_confidence | suppressed_policy_block
```

State rules:

- Published workflow definitions and official document templates are versioned;
  running instances keep the version snapshot used at submit time.
- Buttons are state-driven: action availability depends on current state, role,
  delegation, timeout, and document level.
- Sealed/signed/archived files cannot be silently edited. Correction requires
  new version, reason, operator, timestamp, and retained evidence.
- AI output cannot skip workflow_human_gate. It may draft, summarize, search, or
  propose, but accountable users confirm consequential state changes.

## Metric / Indicator Governance

| Metric | Caliber | Source | Owner |
|---|---|---|---|
| todo_on_time_close_rate | closed todos before deadline / due todos | todo + workflow | operations owner |
| workflow_average_duration | completed workflow duration by definition/version | workflow engine | process admin |
| node_timeout_count | workflow nodes exceeding configured SLA | workflow engine | process admin |
| return_reject_rate | returned/rejected instances / submitted instances | workflow engine | process owner |
| official_document_issue_cycle | time from draft submit to issue | document module | office/document owner |
| document_read_completion_rate | required readers completed reading / required readers | document distribution | document owner |
| meeting_resolution_close_rate | closed meeting resolution tasks / generated tasks | meeting + task | meeting owner |
| supervision_overdue_count | overdue supervision tasks by org/owner | supervision module | executive office |
| knowledge_answer_citation_rate | AI answers with valid cited sources / AI answers | knowledge + AI trace | knowledge owner |
| helpdesk_sla_breach_count | internal service tickets exceeding SLA | helpdesk | service owner |
| mobile_approval_success_rate | mobile approvals completed without retry/failure | mobile + workflow | product owner |
| e_signature_failure_rate | confirmed failed attempts / submitted attempts in cohort, unknown outcomes and later revocations shown separately | e-signature service | legal/IT owner |

Every metric must state subject, denominator, time window, org scope, data
freshness, owner, and whether exports use masked or raw values.

## AI Context Sources

| Context | Source | Freshness | Permission Scope | Risk |
|---|---|---|---|---|
| workflow/form history | workflow engine | real-time | handler, owner, authorized manager | approval opinion leakage |
| official documents | document module/archive | versioned | document level + distribution scope | confidential document exposure |
| knowledge/SOP/wiki | knowledge base | daily/versioned | asset permission | stale policy answer |
| org/user/role data | organization platform | real-time/daily | org_permission_scope | horizontal or vertical overreach |
| meeting transcripts/minutes | meeting service | real-time/versioned | participant/authorized roles | sensitive decision leakage |
| cloud documents | doc collaboration platform | real-time/versioned | document ACL | comment/version leakage |
| service tickets | helpdesk | real-time | requester/assignee/service owner | personal or HR data leakage |
| finance/expense/contract refs | finance/legal systems | real-time/versioned | role and field masks | money/legal decision risk |

```yaml
ai_office_context_source:
  source_id:
  owner_system:
  permission_check:
  freshness_sla:
  sensitivity_level: public | internal | confidential | secret
  allowed_ai_use: search | summarize | draft | classify | propose_action
  prohibited_ai_use:
  citation_required: true
  human_gate_required: true | false  # resolve per action and authorized policy; not a default
  audit_fields: [trace_id, user_id, role_id, object_id, source_version, used_at]
```

## Content / Knowledge Assets

**中文阅读提示**

**公文管理**（发文、收文、拟稿、签发、official document）：文稿、正式编号、签发和发布有不同权威；历史证据与当前修改分开。

**档案归档**（归档、档案、保管期限、archive、retention）：归档对象、正式版本、保管和更正需要可追溯，不能只用文件名判断权威。

| Asset | Use | Governance |
|---|---|---|
| workflow templates | request/approval lifecycle | owner, version, effective date, deprecation |
| official document templates | format, header, numbering, distribution | office authority, template version |
| policies and SOPs | knowledge Q&A, workflow rules, service answers | issuer, effective date, applicability |
| org/role dictionaries | routing and permissions | HR/admin owner, sync cadence |
| meeting minutes/resolutions | task generation and decision trace | publisher, participant scope, version |
| seal/signature rules | e-signature workflow | legal/IT owner, certificate status |
| helpdesk solution library | internal service triage | service owner, rating, update date |
| AI prompt/model registry | assistant behavior | golden cases, owner, rollback |

Vendor capability register should be treated as source evidence, not product
truth. Domestic OA and work platforms commonly contribute patterns such as
workflow/document/portal strength, IM and cloud docs, low-code app building,
customer contact, e-signature, knowledge management, AI assistant, and
Xinchuang/private deployment. Global collaboration platforms commonly
contribute patterns such as team workspace, shared docs, workflow automation,
employee service center, knowledge search, task/project tracking, and AI
summarization. A PRD must state which benchmark pattern is in scope and which
is deliberately deferred.

## Core Workflows

**中文阅读提示**

**报销费用**（报销、费用申请、差旅、reimbursement、expense）：申请、审批、付款和入账分别有结果，失败重试须避免重复支付。

**任务督办**（待办、催办、办结、任务闭环、task、supervision）：任务分派、处理、验收和关闭需要可见证据，超期或拒绝须能继续处理。

### 会签通过后，报销款去了哪里

**先找卡点。** 拿一笔“已经同意，仍没收到钱”的报销，请报销人、审批人和财务各指出最后一张凭据。有人同意、**会签通过**、财务接单和实际付款分别在何处能查？若钱已到账而门户仍在催办，优先修正回执读取，不增加审批节点。

**交给开发和测试同一笔。** 假设制度要求甲乙全同意后转财务，任一人拒绝即结束。员工提交 800 元报销，甲在手机同意，重开后乙仍有待办，财务无单。乙同意后财务应能按这笔申请查到唯一一张 800 元待付单，员工看到待付款。只有按约定取得该单的付款成功凭据才显示已付。

**换一个动作。** 若乙拒绝，申请人能查到原因，财务无单。若甲乙都同意而财务接单超时，审批结果保留，接单结果待查。由有权经办人按原申请查单，已接单只补回执，明确未接单才重试。旧待办重复提交时重查本轮节点，避免二次转单。回归时从手机和电脑分别重开，再到财务端查单数和金额。

**验证有无改善。** 选改前改后同一流程、相同观察时长内已通过且应交财务的申请，按申请去重。核对超过约定时限仍未接单的占比，另列待查、重复接单和实际付款耗时。若接单变快但付款没变，回到财务环节查原因。

**常用流程与交接结果**

| Workflow | Actors | Trigger | State Change | Success Result |
|---|---|---|---|---|
| unified todo handling | employee/manager | todo created by workflow/document/task | pending -> processing -> closed | work item closed with evidence |
| workflow approval | submitter/approver/admin | form submitted | draft -> running -> completed/returned/rejected | decision, opinion, audit, notification |
| **公文流转** / official document issue | drafter/document officer/leader | document draft submitted | draft -> reviewing -> issued -> archived | numbered, distributed, archived document |
| meeting to resolution | organizer/participant/resolution owner | meeting ends | minutes_pending -> closed; tasks created | resolutions assigned and traceable |
| supervision follow-up | executive office/target org | key task created or overdue | executing -> completed/closed | deadline, reminders, evidence, closure |
| knowledge Q&A | employee/AI assistant | question submitted | generated -> reviewed/used | cited answer or safe refusal |
| helpdesk service | employee/service owner | service request created | new -> resolved -> closed | requester confirms or timeout closes |
| e-signature | applicant/legal/signer | sign request approved | pending -> signed/failed | valid signature record and file hash |
| low-code app publish | business admin/platform admin | app configured | draft -> published -> updated/deprecated | governed form/workflow/report app |
| mobile approval | mobile employee/manager | todo opened on mobile | pending -> processed | server-validated action with fallback |

## Role Path Patterns

**中文阅读提示**

**委托交办**（临时授权、代办、转交、改派、delegation、assignment）：委托对象、范围、生效和到期分别定义，旧待办和正在提交的动作需要重查资格。

| Role | Entry | Core Actions | Forbidden Actions | Exit |
|---|---|---|---|---|
| Employee | portal/mobile todo | submit form, handle todo, read docs, ask knowledge | approve own restricted process unless rule allows | work submitted/handled |
| Department Manager | dashboard/todo | approve, return, assign, supervise, view dept metrics | view other departments without scope | accountable decision |
| Executive | cockpit/supervision | inspect exceptions, create supervision, sign/approve high-level items | edit raw workflow/document records silently | exception closure |
| Document Officer | document workspace | number, distribute, archive, withdraw by rule | change issued content without version | document lifecycle closed |
| Meeting Organizer | calendar/meeting module | schedule, collect agenda, publish minutes, create tasks | falsify participant confirmation | resolutions traceable |
| Process Admin | workflow designer | configure templates, nodes, SLA, permissions | modify running instance without audit | versioned workflow |
| HR/Finance/Legal | specialty workspace | handle personnel, expense, contract, seal processes | bypass human gate or field masking | compliant decision |
| IT/Helpdesk | service desk | assign, resolve, maintain solution library | access unrelated personnel/finance data | service closed |
| Auditor | audit center | inspect logs, exports, signatures, data access | alter business records | evidence exported |
| AI Assistant User | search/assistant panel | ask, draft, summarize, propose action | let AI publish/approve/sign directly | reviewed suggestion |

## UI / Mobile Patterns

Stable test identifiers for OA prototypes:

| Pattern | Recommended `data-testid` / `data-action` |
|---|---|
| portal and unified todo | `page-portal`, `table-unified-todo`, `btn-handle-todo` |
| workflow approval | `page-workflow-center`, `form-workflow-submit`, `btn-approve`, `btn-return`, `modal-approval-opinion` |
| official document | `page-official-document`, `btn-issue-document`, `btn-distribute-document`, `btn-archive-document` |
| meeting and resolution | `page-meeting`, `btn-publish-minutes`, `table-resolution-tasks` |
| supervision | `page-supervision`, `btn-create-supervision`, `btn-escalate-supervision` |
| knowledge and AI assistant | `panel-ai-office-assistant`, `btn-review-ai-suggestion`, `badge-source-citation` |
| e-signature | `modal-signature-confirm`, `btn-apply-seal`, `badge-signed-file` |
| low-code workflow | `page-lowcode-app`, `canvas-workflow`, `btn-publish-workflow-version` |
| mobile approval | `page-mobile-todo`, `btn-mobile-approve`, `banner-offline-draft` |

Product Truth view examples:

- `M01-V01`: portal and unified todo cockpit.
- `M02-V01`: workflow approval center.
- `M03-V01`: official document workspace.
- `M04-V01`: meeting and resolution workspace.
- `M05-V01`: supervision and task tracking.
- `M06-V01`: knowledge and AI office assistant.
- `M02-V01-mobile`: mobile approval when layout/offline behavior differs.

Mobile rules:

- Mobile approval must show object title, applicant, current node, opinion
  history, attachments, permission, and offline/failure state.
- Offline mode may save drafts, but approve/reject/sign/seal/archive must wait
  for server validation.
- PC+mobile consistency must preserve the same business state machine, audit,
  data permission, and domain events.

## Policy / Privacy Constraints

**中文阅读提示**

**组织权限**（机构、部门、超管、超级管理员、数据范围、租户隔离、org permission、access control、administrator）：分别说明组织边界、角色、数据范围与动作授权；权限名称不能代替具体授权条件，继承和例外以项目确认的规则为准。

**电子签章**（用印、盖章、电子签名、e-signature、seal）：印章或签名使用需明确操作者、对象及授权，不能把预览当正式签署。

- Data minimization: every role path must justify access to org, person,
  document, approval opinion, finance, HR, legal, or meeting content.
- Permission isolation: org_permission_scope must cover menu, action, data,
  field, document level, export, mobile, API, and AI context retrieval.
- Approval accountability: define workflow_human_gate for consequential approvals, official issue, seal/signature, payments and personnel-right decisions according to applicable authority. Do not add individual human approval to explicitly authorized routine routing, indexing or ordinary archiving. Approval that is a prerequisite for publication does not itself execute publication.
- Document integrity: issued, sealed, signed, or archived documents use
  versioned correction/withdrawal, not silent overwrite.
- E-signature: establish the applicable signing method, signer authority, integrity and verification evidence. Where PKI/CA is adopted, check certificate validity/revocation and the required hash/time evidence; CA is not a universal requirement for every electronic signature.
- 党政机关公文按《党政机关公文处理工作条例》第 22、25 条核对签发与印发前复核。签批后需实质修改时，报原签批人复审。企业普通报销不据此增加复审。
- 《电子印章管理办法》第 3、21—24、35—37 条区分规定范围内的用印、仅内部业务用章、其他国家机关及涉密情形。适用时保存签章过程，验证数据及签章时印章的有效性。今日已到期不能单独推翻过去的签章，也不能凭旧文件上的图形再次用印。
- 《电子档案管理办法》第 16—18 条规定电子文件与元数据一并归档。党政机关电子公文归档时去除电子印章的数字签名信息，保留印章图形，其他组织机构归档可参照。另按第 21、22 条核对向档案馆移交的档案，其印章也只保留图形。移交方及档案馆分别检测真实性、完整性、可用性和安全性，接收方检测合格、办交接并登记入库才可据此确认接收。不要把归档处理反用到待验签的业务原件。
- Sensitive export needs permission, purpose, audit and a retention/deletion rule; watermarking follows the applicable protection policy rather than an assumed universal mandate.
- AI boundary: AI suggestions require citation, confidence/quality boundary,
  forbidden write scope, fallback, and review record.
- Test/shadow data: automated tests must not create real approval, seal,
  payment, personnel, or official-document side effects.
- Compliance/source freshness: PRDs must record applicable laws, company
  policies, government/SOE rules, privacy/security requirements, and deployment
  constraints such as private deployment, Xinchuang, or cross-border data.

## Domain Test Scenarios

| ID | Scenario | Expected Result |
|---|---|---|
| OA-001 | Employee submits expense workflow and manager returns it | instance returns to configured node with opinion, editable fields, audit, and todo |
| OA-002 | Approver opens a stale todo after another approver has processed it | system blocks duplicate action and refreshes current state |
| OA-003 | Official document is issued then needs correction | correction requires new versioned evidence; original remains auditable |
| OA-004 | Meeting minutes publish three resolutions | resolution tasks are created with owner, deadline, reminders, and close evidence |
| OA-005 | Supervision task is overdue | reminder/escalation creates visible owner action and audit trail |
| OA-006 | Employee asks AI to summarize a confidential document outside scope | AI refuses or hides source; access is audited |
| OA-007 | Mobile manager approves during weak network | draft opinion is preserved; final approval waits for server validation |
| OA-008 | Workflow definition changes while old instances are running | old instances continue on snapshot version; new submits use new version |
| OA-009 | PKI/CA signing certificate is expired | signing is blocked and routed to certificate renewal/manual handling |
| OA-010 | Browser test submits a real approval path | request uses shadow/test mode; no production workflow/seal/payment side effect remains |
| OA-011 | Submitter recalls while parallel approvers are processing, then resubmits | recall uses a configured state guard; stale approvals are rejected; new run/version, opinions and prior audit remain traceable |

## Cross-Domain Requirement Patterns

- `PAT-VERSION-COMPATIBILITY-001`: workflow definitions, forms, document templates and authorization policies keep snapshots for in-flight and historical instances.
- `PAT-FEDERATED-RECONCILIATION-001`: organization, personnel and document metadata synchronized across independent suites need explicit per-field authority and conflict handling.
- `PAT-LONG-RUNNING-JOB-001`: archive transfer, full-text indexing, bulk reminder and large export require observable and recoverable task contracts.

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

- [ ] OA scope is classified: collaboration suite, classic OA, employee
      workspace, government/SOE office, service desk, low-code workflow, AI
      assistant, or mixed.
- [ ] WorkItem, WorkflowInstance, OfficialDocument, Meeting, SupervisionTask,
      KnowledgeAsset, HelpdeskTicket, ESignatureRecord, OrgUnit, and AI
      conversation boundaries are explicit where relevant.
- [ ] Workflow states, node actions, return/reject/terminate/timeout paths, and
      duplicate/stale-state guards are specified.
- [ ] Org, role, data, field, document-level, export, API, mobile, and AI
      permission scopes are explicit.
- [ ] Official document, seal/e-signature, archive, correction, and withdrawal
      rules are versioned and auditable.
- [ ] AI features have source citation, confidence/quality boundary, human
      gate, forbidden write scope, fallback, and linked tests.
- [ ] PC+mobile state consistency and weak-network behavior are defined when
      mobile is in scope.
- [ ] Common OA facts are defined once with existing stable identifiers;
      projections state only relevant differences. Product Truth and `FLD-*`
      identifiers are used only when the selected delivery needs them.
- [ ] The implementer can locate the applicable decision, repeat the same case and verify the result at the receiving office.
