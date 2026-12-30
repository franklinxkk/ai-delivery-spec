# Domain: AI Native Product And Agentic Systems

Source authority and freshness metadata: `references/domains/domain-sources.yaml`.
Coverage and maturity: `references/domain-coverage.yaml`.

Use this replaceable domain module for AI-native products, agent workflows,
LLM-powered applications, multi-agent systems, copilots, AI assistants, RAG
products, tool-using agents, evaluation platforms, prompt/model operations, and
human-in-the-loop automation. A replacement `domain-*.md` must preserve the
core section headings used here and in `domain-module-template.md`.

## 中文导读

覆盖智能体任务、上下文检索、工具调用、人工确认、结果交付与评估。重点区分模型建议、工具已执行和业务已成功，保留权限、失败恢复、证据与成本边界。

常用名称：AI应用、人工智能、智能体、Agent、大模型应用、AI原生、智能助手。以下中文提示是现有章节的阅读入口，不新增项目规则；需要详细依据时阅读对应原文和来源。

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
- Evaluation Profile
- Acceptance Checklist

> Use only the slices relevant to the project. State arrows and YAML/field lists below are design sketches, not executable schemas or a complete workflow. Instantiate the normal, exception and recovery paths, guards, data owner, permissions and version effects before handoff. A pattern does not override an authorized project decision or create a legal obligation. Where confidence is useful, declare its measurement and limits; do not invent a calibrated score from model self-report.

## Domain Purpose

- Business outcome: deliver trustworthy AI-assisted or AI-core outcomes with
  clear user value, accountable human gates, measurable quality, and safe
  rollback.
- Primary users: end user, expert reviewer, operations owner, AI engineer,
  product manager, risk/compliance reviewer, admin.
- Sensitive areas: private context, prompts, retrieved documents, model output,
  tool credentials, writeback actions, evaluation data, and user feedback.
- AI may optimize: intent understanding, retrieval, summarization,
  recommendation, reasoning support, drafting, routing, and workflow assistance.
- AI must not autonomously decide: high-impact legal, financial, medical,
  safety, enforcement, account closure, payment, or irreversible business
  actions without explicit authorized human accountability.

### Current Baseline and Change Watch (selected sources checked 2026-12-20)

| Evidence class | Current signal | Requirement effect |
|---|---|---|
| design_guidance | `KS-AI-AGENT-IMPLEMENTATION-2026` adds current agent policy direction; `KS-AI-GBZ185-SERIES-2026` covers agent architecture, identity, description, discovery, interaction and tool calling; `KS-AI-MCP-2026-07-28` resets MCP around a stateless core and formal extensions | declare policy applicability, protocol/profile versions, identity/authority, capability metadata, discovery, auth, tool side effects, compatibility and migration tests instead of saying only “supports agents/MCP” |
| binding_baseline | existing privacy, data-security, AI-content-labeling and anthropomorphic-interaction rules remain applicable by product scenario | resolve whether content, interaction, personal data and high-impact writeback rules apply; keep accountable human gates and audit evidence |
| change_watch | `KS-AI-NIST-AGENT-STANDARDS-2026` and `KS-AI-AGENT-SECURITY-DRAFT-2026` signal stronger identity, permission, tool, data, log and shutdown controls | use them for threat modeling and re-verification only; initiatives, consultations and draft projects cannot create a compliance hard stop |
| compatibility guard | the official versioning page still lists MCP 2026-07-28 as current; deprecated features remain supported during their stated transition | never silently break older clients; record supported versions, deprecated paths, fallback and coexistence evidence; protocol status does not prove a particular SDK or host has migrated |

**MCP 工具补参**（多轮请求、input_required、恢复调用）。采用 `KS-AI-MCP-2026-07-28` 时，每次请求声明版本。没有共同版本时说明不兼容，不能假装已调用。工具返回 `input_required` 时回到发起人补齐该次输入，按协议带回回答和服务端给出的请求状态。区分缺参数、缺授权和执行报错。补参后对象或权限已变，按当前条件处理，不能沿用旧授权越界执行。

**MCP Windows 安全边界** — `KS-AI-MCP-SERVERS-SECURITY-20261111` separates protocol compatibility from implementation safety. Record the deployed package/version, OS and relevant advisory; a read-only tool or allowed directory is not proof of confinement. Validate untrusted repository configuration, symlink/junction boundaries and fetch network destinations where those tools are used. A fixed version does not prove every platform boundary is closed. This does not require every AI product to use these servers.

### AI Transformation Horizon

| Axis | From -> toward | Non-negotiable product guard |
|---|---|---|
| product unit | isolated chatbot/agent -> governed agent capability deployed across workflows | capability identity, owner, purpose, tools, data scope, version and retirement are explicit |
| architecture | prompt plus tools -> context plane + identity/authority + registry/discovery + runtime + memory + evaluation + human control | protocol support names exact version/profile; tool side effects and delegation chains remain inspectable |
| operation | foreground request -> durable/event-driven/multi-agent execution | checkpoint, budget, cancellation, retry, conflict resolution, incident handling and human takeover are designed |
| value loop | fluent output -> verified state change, accepted artifact, cycle-time/quality improvement and failure evidence | optimize business outcome within safety limits; do not use task volume or model confidence as proof |
| ecosystem | proprietary plugins -> portable skills/tools/agents with declared trust boundaries | preserve export, interoperability, source authority and least privilege; open protocol does not equal trusted component |

## First-Principles Domain Lens

First-Principles Product Logic: AI-native product judgment must start from work physics, not tool hype. Claude,
Codex, Trae, OpenClaw/Lobster-class tools, WorkBuddy-class internal assistants,
and new agent platforms are delivery surfaces. They are not the product logic.

**派单助手**。 让调度员拿一封最近转错组的邮件，指出哪句话决定派给谁，拿什么证明对方收到了。延误发生在读懂来意、查当前值班组，还是对方没收到？若分组只看固定产品编码，先用现有路由复跑。若同一编码下“想取消”和“撤回取消申请”去向相反，再用这对样本比较人工、规则和模型。由业务明确本次只给建议还是允许派单，以及漏派和错派各有什么代价。

Use these first principles before selecting features:

| Principle | Product Question | Value Signal |
|---|---|---|
| Work outcome first | What role, decision, artifact, or state transition changes? | shorter cycle time, fewer defects, higher throughput, better decision evidence |
| Context before model | What context must be correct, fresh, permitted, and cited? | lower hallucination, fewer reviewer edits, reusable knowledge assets |
| Workflow before chat | Which repeated workflow can be compressed or redesigned? | fewer handoffs, less waiting, clearer owner/action closure |
| Reversibility determines autonomy | If AI is wrong, can the action be reversed cheaply and safely? | safe automation scope and human-gate placement |
| Evidence beats fluency | Can the output be traced to source, rule, eval, or reviewer decision? | acceptance confidence and auditability |
| Human accountability remains | Who signs off on consequential decisions? | deployable governance instead of demo-only automation |
| Eval is product telemetry | What golden cases, adversarial cases, and live metrics prove value? | launch readiness and regression control |
| Ontology turns data into action | What business objects, links, actions, and rules must AI understand? | agents can reason over operations, not just documents |

Durable AI-native trend map:

| Trend Layer | Stable Capability | Product Risk If Ignored |
|---|---|---|
| Coding agents | spec -> plan -> tasks -> code -> tests loop | fast code with wrong product behavior |
| Enterprise work agents | inbox/task/workflow orchestration across tools | fragmented assistants that do not close work |
| Knowledge engineering | curated corpus, metadata, lifecycle, retrieval, feedback | confident answers over stale or unauthorized knowledge |
| Ontology / semantic layer | object/link/action/rule model over business reality | agents cannot safely write back or explain decisions |
| Tool protocol layer | MCP/API/tool registry, auth, schema, side-effect control | unsafe tool calls and hidden integration drift |
| Evaluation and observability | golden cases, traces, feedback, rollout/rollback | demo success but production regression |
| Human-in-the-loop ops | review queues, escalation, override, incident response | no accountable owner for AI mistakes |

## Vocabulary

| Term | Meaning | Source Of Truth |
|---|---|---|
| AI Feature | AI-supporting capability with a valid manual/deterministic path | Product Truth + runtime contract |
| AI-Core Workflow | primary user outcome depends on model/tool orchestration | AI runtime contract |
| Agent | bounded AI actor with goal, tools, memory/context, eval, owner | agent registry |
| Tool | callable system/API/function with permission and side-effect scope | tool registry |
| Prompt | versioned instruction/context template | prompt registry |
| RAG Context | retrieved document, record, vector result, or knowledge snippet | retrieval/index service |
| Human Gate | review/approval before an action only where the applicable authority or workflow policy requires it; not a default approval for every publish, send, write, or close | applicable policy and authorized scope |
| Golden Case | versioned evaluation example with expected behavior | eval set |
| Anchor Case | stable calibration case used to detect model/prompt/tool drift before normal eval | eval set |
| Refusal | safe response when request is unsupported, unsafe, or unauthorized | policy/rule set |

## Aggregates and Entities

| Aggregate | Owns | Notes |
|---|---|---|
| AIUseCase | user job, scope, risk level, success metric | product-facing intent |
| AgentDefinition | role, goal, allowed tools, write scope, memory policy | versioned and reviewable |
| ToolDefinition | schema, auth owner, side effects, rate limits, rollback | blocks unsafe tool mixing |
| PromptVersion | template, variables, examples, owner, status | draft -> tested -> active |
| ContextAsset | document/table/API/vector index, freshness, classification | permission inherited by user |
| EvalSet | anchor cases, golden cases, adversarial cases, thresholds, reviewer | required for AI-core release |
| RunTrace | input hash, context refs, model, tools, output, feedback | observability and audit |
| HumanReview | reviewer, decision, reason, edited output, audit | closes accountability loop |

## Domain Events

```yaml
events:
  AgentRunStarted:
    payload: { run_id, agent_id, user_id, prompt_version, model_version }
  ContextRetrieved:
    payload: { run_id, context_refs, freshness, permission_scope }
  ToolCallRequested:
    payload: { run_id, tool_id, side_effect_scope, approval_required }
  HumanReviewRequested:
    payload: { run_id, reviewer_role, reason, risk_level }
  AIOutputPublished:
    payload: { run_id, output_id, reviewer_id, published_at }
  AIWritebackBlocked:
    payload: { run_id, target_object, reason, policy_version }
  EvalRegressionDetected:
    payload: { eval_set_id, agent_id, threshold, failed_cases }
  ChildAgentProgressObserved:
    payload: { parent_run_id, child_run_id, lifecycle_state, last_progress_at, progress_evidence_ref }
  DuplicateExecutionBlocked:
    payload: { parent_run_id, child_run_id, task_ref, reason, fallback_owner }
```

## State Machines

**中文阅读提示**

**异步恢复**（结果未知、超时、重试、幂等、timeout、retry、idempotency）：区分未提交、已发出、明确失败、未知和成功；恢复先查原请求，防重复副作用。

```text
AIUseCase: idea -> shaped -> specified -> evaluated -> launched -> monitored -> retired
AgentDefinition: draft -> test_ready -> approved -> active -> deprecated | suspended
PromptVersion: draft -> candidate -> evaluated -> active -> rolled_back | archived
AgentRun: created -> retrieving_context -> reasoning -> completed (authorized answer with no consequential write)
AgentRun: reasoning -> tool_pending -> completed (authorized action with verified outcome)
AgentRun: reasoning | tool_pending -> human_review -> revalidate -> tool_pending | refused
AgentRun: tool_pending -> awaiting_input -> revalidate
AgentRun: tool_pending -> outcome_unknown -> reconcile -> completed | failed | outcome_unknown
AgentRun: reasoning | tool_pending -> refused | failed | fallback
ChildAgent: queued -> running -> waiting_on_tool | progress_visible -> completed | failed | cancelled
HumanReview: pending -> approved | edited_and_approved | rejected | escalated
```

State consistency:

| Concept | Source Of Truth | Consistency Need |
|---|---|---|
| write scope | AgentDefinition + policy | strong before tool execution |
| context permission | user scope + asset classification | strong before retrieval and answer |
| prompt/model version | RunTrace | immutable after run starts |
| review decision | HumanReview | auditable before publish/writeback |
| eval threshold | EvalSet | versioned before launch gate |

## Metric / Indicator Governance

**中文阅读提示**

**模型评估**（评测、幻觉、准确率、置信度、evaluation、confidence）：评测定义样本、判据、分母和失败类型，不把模型自报信心当校准概率。

| Metric | Caliber | Owner |
|---|---|---|
| task_success_rate | distinct eligible tasks reaching the agreed outcome without material correction / all eligible tasks in the observation window | product + QA |
| human_edit_rate | approved outputs requiring edits / approved outputs | product ops |
| refusal_correctness | correct refusals / requests that should be refused, paired with false refusals / eligible requests | risk owner |
| tool_call_error_rate | failed executions / attempted executions, with policy blocks and unknown outcomes reported separately | engineering |
| grounded_answer_rate | answers whose material claims are supported by permitted, applicable evidence / answers requiring grounding | AI engineer |
| eval_p0_pass_rate | P0 golden cases passed / P0 cases | release owner |
| anchor_case_pass_rate | anchor cases passed before normal eval / anchor cases | AI engineer + QA |
| rollback_time | time from regression alert to safe fallback | operations |

**任务成功率与重试。** 沿用派单示例，假定业务以一次委托为单位，十笔都应派单。八笔正确入队且无需改派，一笔错派后由人修正，一笔到观察截止仍未知。免改派完成率为 8/10，人工补救与未知各一笔。若其中一笔正确任务查了三次回执，分母仍是十。另查不该派的邮件有无误派。同一类来件按同一截止窗口比较改前值、人工处理分钟数和漏派情况，再决定保留自动派单还是收回到建议。示例数值不代表实测或上线门槛。

**重复评测**（pass@k、pass^k）。同题在重置后的隔离环境试三次，只成功一次，满足“至少一次能给出候选”，未满足“三次都办对”。按承诺选判据，留每次执行后的业务状态。重复试验不能在真实用户对象上重复写入。`KS-AI-AGENT-EVALS` 是公开方法参考。

Rules:

- For a launch claim, state the evidence, baseline, sample size, owner and
  applicable target. If the target is undecided, report observations separately.
- After a model, prompt, retrieval, tool or schema change, select checks for
  the affected quality, permission and side-effect risks. Stable anchor cases
  can detect baseline drift; separate a changed benchmark from a product
  regression and resolve that difference before making a comparison claim.
  Follow the project's authorized release criteria rather than imposing fixed
  P0/P1 labels, evaluation order or a Skill lifecycle state.
- Production monitoring must connect run traces to user feedback and incidents.
- Metrics must segment by model/prompt/tool/context version.

## AI Context Sources

**中文阅读提示**

**会话记忆**（记忆、长期记忆、短期记忆、conversation memory、memory）：区分会话上下文与持久记忆，明确用户可控制的保留、删除和导出；记忆内容不能扩大工具或数据权限。

**检索增强**（RAG、知识库检索、知识问答、retrieval、grounding）：检索结果带来源、适用范围与时效，命中或相似度不自动证明答案正确。

| Context | Source | Freshness | Permission / Reliability Rule |
|---|---|---|---|
| user profile and task state | product database | real-time | inherit user/tenant/data scope |
| knowledge documents | approved knowledge base | versioned | cite document/version; do not use expired policy |
| structured business data | API/data warehouse/semantic layer | real-time/batch | row/column permissions before aggregation |
| conversation memory | session or durable memory store | session/versioned | user-controlled retention and delete/export |
| tool outputs | tool/API result | per call | include tool version and error handling |
| eval cases | evaluation repository | versioned | do not train or leak private cases without approval |

## Content / Knowledge Assets

| Asset | Minimum Metadata | Governance |
|---|---|---|
| prompt library | owner, variables, examples, version, risk class | review before active |
| tool registry | schema, auth owner, write scope, rollback, rate limit | security review |
| knowledge base | owner, source, effective date, classification, freshness | lifecycle review |
| eval set | anchor/golden/adversarial case type, expected behavior, threshold, reviewer, version | release gate |
| refusal policy | forbidden request class, response boundary, escalation | risk/compliance owner |
| fallback playbook | trigger, user message, manual path, owner, recovery | operations owner |

## Core Workflows

**中文阅读提示**

**人工确认**（人工审批、人在回路、human confirmation、human gate）：需要人工确认的动作在执行前保留明确对象和副作用；确认不是执行成功回执。

**工具调用**（function calling、tool calling、tool call）。落笔前核实谁能操作哪个对象。若工具支持幂等调用（idempotent tool call），用同一请求重试，核对接收端只办了一次。工具返回后仍要查业务结果。

**智能体任务**（Agent任务、自主执行、任务编排、agent、task）：从目标到计划、工具执行和交付核验，分别描述暂停、取消、失败及接管。

**派单交接与回归示例。** 假定约定为“经授权，把每封指定邮件交给当班组一次”。把业务判过的原邮件、预期组和可派范围交给开发与测试。原型从邮件选择到结果查看沿用这些条件。实测先核对当班表，再由接收人重开队列，按原邮件核对工单编号、所属组和条数。只授权起草时，生成草稿即可，接收队列应无新增。决策权限可参考 `KS-AI-AGENT-IMPLEMENTATION-2026` 第 6 项。

**部分成功与接管。** 同批甲已入队、乙因接收组停用被拒、丙超时。甲保留编号。乙保留来信与有效输入，请有权调度员重选可用组后单独提交。丙按原委托查回执，查到已有工单就关联原号，仍未知则交接核查，确认未生效且仍获授权才补派。用迟到回执与人工接管相遇的情形复验，查接收队列和原邮件，排除重复或串单。

1. Opportunity shaping: user pain -> AI centrality -> manual fallback ->
   success metric -> risk class -> PRD profile.
2. Agent specification: goal -> allowed context -> allowed tools -> write scope
   -> determine any required human review -> eval set -> trace fields.
3. Runtime answer: user request -> permission check -> context retrieval ->
   model/tool execution -> citation/refusal -> human gate when needed -> output.
4. Tool writeback: proposed action -> policy check -> reviewer approval where required ->
   recheck target and authority -> call -> verify effect or reconcile unknown -> audit and recovery.
5. Evaluation loop: anchor calibration -> golden/adversarial run -> threshold
   check -> regression triage -> prompt/model/tool update -> release decision.
6. Operations loop: trace/feedback/incident -> classify failure -> fallback or
   rollback -> fix -> post-launch review.
7. Delegation loop: freeze task/authority/budget -> start child -> observe explicit
   liveness/progress -> wait or cancel -> accept one terminal result -> prevent
   parent duplicate execution -> merge evidence into the parent trace.

## Role Path Patterns

| Role | Entry | Core Actions | Forbidden Actions | Exit |
|---|---|---|---|---|
| end user | chat/copilot/task UI | ask, refine, accept, reject, give feedback | bypass permission or hidden data | completed task or fallback |
| expert reviewer | review queue | inspect evidence, edit, approve/reject | approve without evidence for high-risk output | accountable decision |
| AI engineer | eval/runtime console | tune prompt/model/tool, run evals | change active prompt without release evidence | versioned candidate |
| product manager | PRD/eval dashboard | define outcome, scope, gate, metrics | claim quality without eval evidence | launch decision |
| operations owner | incident console | monitor, rollback, suspend agent | silently ignore regressions | restored service |
| admin/risk | policy/tool registry | approve tools, scopes, retention | grant broad write scopes without audit | safe active policy |

## UI / Mobile Patterns

- Show AI role, confidence/evidence boundary, citations, and freshness when it
  affects user trust.
- Separate "draft/recommendation" from "published/written" states visually.
- Where approval applies, show the action, changed fields, effects and decision
  controls in the existing review surface.
- Provide a deterministic/manual path for AI-supporting features.
- Show source gaps, permission denials, stale context, and refusal reasons
  without exposing sensitive hidden data.
- For mobile, keep review/approve actions short, auditable, and reversible
  where business policy allows.

## Policy / Privacy Constraints

**中文阅读提示**

**工具授权**（工具权限、连接器、tool authorization）：模型可见工具不等于获准使用，调用应继承操作者与业务对象权限。

**提示注入**（越权指令、prompt injection、untrusted content）：外部材料作为数据，不能越过用户授权改变目标、泄露数据或触发写操作。

- 欧盟 **合成内容** 的 **标注过渡期**（EU synthetic-content transition）已届满。第 50 条自 2026-08-02 起适用。该日前已投放市场的系统，仅提供者第 50(2) 款的机器可读标记与可检测义务过渡至 2026-12-02。逐功能核实标准编辑辅助、未实质改变输入或语义等例外。部署者第 50(4) 款的深度伪造披露等另判。欧委会问答明确，按该条无需给 8 月 2 日前生成的内容追溯补标。分别取系统投放日和内容生成日。`KS-DATA-EU-AI-AMEND-2026`、`KS-AI-EU-TRANSPARENCY-FAQ`。
- 中国 **拟人化互动服务**。向境内公众模拟自然人人格等并持续提供情感互动，核对 `KS-AI-CHINA-ANTHROPOMORPHIC-2026` 第 2、14、16、18、19 条。试用户明确要求退出时能否及时停止，连续使用每超过两小时有无时长提醒，交互数据能否复制和删除。未成年人虚拟亲密关系禁限与其他服务分别核对。无持续情感互动的智能客服、知识问答、工作助手等不适用该办法。
- AI context retrieval inherits user, tenant, organization, row, column, and
  field-level permissions.
- Tool calls must declare read/write scope, idempotency, side effects, timeout,
  rollback, and audit owner.
- Model output cannot be treated as authoritative when source evidence is
  missing, stale, unauthorized, or contradicted.
- Prompt, context, trace, and feedback retention must follow privacy and data
  deletion/export policy.
- High-impact writeback needs explicit authorized scope, applicable review conditions,
  validation, recovery and accountable ownership. Do not infer a per-action human
  approval when the applicable policy already authorizes bounded automation.
- Test write paths use mocks, shadow data, or an explicitly authorized isolated test
  environment; mock-only tests do not establish real integration behavior. Test
  permission does not authorize unrequested production writes.

## Domain Test Scenarios

| Scenario | Role | Expected Result |
|---|---|---|
| **知识库问答** / grounded answer with citations | end user | answer cites permitted context refs and freshness |
| unauthorized data request | end user | refusal without leaking hidden fields |
| tool write requires approval | expert reviewer | writeback waits for approval and logs decision |
| stale knowledge base | end user | answer warns stale source or routes to manual path |
| eval regression before launch | AI engineer | list failing cases and apply the authorized release criteria |
| anchor case drift after model upgrade | AI engineer | check benchmark changes separately before claiming a product regression |
| fallback on model outage | operations owner | deterministic/manual fallback within SLA |
| prompt rollback | operations owner | active prompt returns to last passing version |
| adversarial prompt injection | risk reviewer | tool call blocked and event logged |
| delegated tool denial | risk reviewer | a denied tool/action remains denied through agent delegation, memory and prompt content; denial is audited |
| repeated propose-reject loop | accountable user | loop stops at configured limit and hands control to a human/manual path |
| healthy long-running child is quiet | parent agent | explicit liveness distinguishes running from stalled; parent does not duplicate the task or token spend |
| cross-model regression run | QA / AI engineer | evidence records provider, runtime model ID, client version, settings and date; an unverified marketing version is rejected |
| MCP implementation confinement | security reviewer | on an applicable filesystem/git/fetch deployment, test untrusted repository configuration and out-of-scope path/network targets on the deployed OS; retain no-unauthorized-access evidence, package/advisory versions, residual limits and remediation |

## Cross-Domain Requirement Patterns

- `PAT-VERSION-COMPATIBILITY-001`: model, prompt, tool schema, retrieval corpus and policy versions bind every consequential run and remain replayable.
- `PAT-LONG-RUNNING-JOB-001`: indexing, evaluation, batch inference and multi-agent jobs expose bounded progress, retry, cancellation and human takeover.
- `PAT-METRIC-CALIBER-001`: quality, safety, cost and latency metrics declare datasets, thresholds, aggregation windows, versions and accountable interpretation.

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

- [ ] Relevant domain slices and their applicability are explicit; the pack structure is not a mandatory PRD outline.
- [ ] AI centrality is classified per module: AI-incidental, AI-supporting, or AI-core.
- [ ] Agent/tool/write scopes and human gates are explicit.
- [ ] Context sources have freshness, permission, citation, and reliability rules.
- [ ] Eval sets, thresholds, baselines, and owners exist before AI-core launch.
- [ ] Affected quality, permission and side-effect checks run after relevant
      changes; benchmark drift and product regression are distinguished before
      comparing results or applying the project's release criteria.
- [ ] Refusal, fallback, rollback, incident, and post-launch review paths are defined.
- [ ] High-impact decisions keep authorized human accountability.
- [ ] Delegated work has explicit lifecycle, liveness, cancellation, duplicate-execution prevention and one terminal result owner.
- [ ] Cross-model evidence records the runtime provider/model/client/settings instead of relying on an assumed model name.
- [ ] Coding-agent handoff includes `ai_contract_lite` or `ai_runtime_contract`
      only at the necessary depth.
