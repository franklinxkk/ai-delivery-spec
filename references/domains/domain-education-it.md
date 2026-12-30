# Domain: Higher-Education Informationization / 高校教育信息化

Source authority and freshness metadata: `references/domains/domain-sources.yaml`.
Coverage and maturity: `references/domain-coverage.yaml`.

Use this replaceable domain module for higher-education digital campus, vocational college digital transformation, academic affairs, student affairs, research administration, teaching quality, smart classroom, professional/program construction, one-stop service, data governance, data middle platform, AI assistant, and education data/BI scenarios.

This module is distilled from multi-year higher-education informationization materials. Keep customer/project details out of the public protocol; preserve reusable domain rules only.

## 中文导读

覆盖学生与学籍、课程与班级、选课学习、考试成绩、补考及培训档案。重点是身份与学期、学习证据、成绩生效和角色边界；学校及行业政策不能由样例替代。

常用名称：教育、教务、学工、教育信息化、校园、高校、培训平台、学习平台。以下中文提示是现有章节的阅读入口，不新增项目规则；需要详细依据时阅读对应原文和来源。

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

- Business outcome: make university teaching, learning, student growth, research activity, campus service, quality diagnosis, professional construction, and data governance visible, serviceable, measurable, and continuously improvable.
- Primary users: school leaders, academic affairs office, student affairs office, research office, teaching quality office, departments/colleges, program directors, professional-group leaders, teachers, counselors, students, data center/network office, IT administrators, external evaluators.
- Sensitive areas: student identity, grades, awards/punishments, financial aid, mental-health risk, employment data, attendance/location, classroom video/audio, teacher evaluation, research projects, research funding, contracts/IP, personnel data, and cross-system master data.
- AI may optimize: policy Q&A, one-stop service guidance, learning/career suggestions, counselor work assistance, data Q&A, classroom quality analysis, teaching report drafting, form/process filling, and risk hints.
- AI must not decide automatically: student disciplinary action, scholarship/aid final result, psychological crisis classification, final grades, graduation eligibility, teacher performance conclusion, official evaluation result, or any legally/accountably binding school decision.
- Representative system families to abstract from: academic affairs suites such as training-plan, course, scheduling, selection, exam, score, graduation-audit, and textbook management; learning/teaching platforms with course resources, classroom interaction, homework, analytics, and AI classroom signals; student-affairs platforms covering one-stop community, counselor workbench, aid/award/sanction/dorm/safety/employment; research management platforms covering project, fund, contract, output, IP, ethics/integrity, and achievement transformation; university data platforms covering standards, master data, indicators, reports, and dashboards.

### Current Baseline and Change Watch

本次重点核对日期为 2026-12-20。各来源的核对范围及日期见 `domain-sources.yaml`。下列交付示例用假设数据演示可选规则，实际取舍回填项目原稿。

| Evidence class | Current signal | Requirement effect |
|---|---|---|
| binding_baseline | `KS-EDU-STUDENT-41` 第 2、13、18 条 | 普通高等学历教育范围内，考核与成绩评定方式、不合格课程能否补考或重修由学校规定。成绩须真实完整记载、出具，补考或重修取得的成绩应标注。培训平台另查适用依据。 |
| binding_baseline | `KS-EDU-AI-PLUS-2026` 第（二）（八）（十六）项 | 高校课程、智能评卷和安全治理属政策方向。核实学段、当地实施办法及学校授权后，再定哪些环节可以自动执行。 |
| design_guidance | `KS-EDU-DIGITAL-CAMPUS`、`KS-EDU-UNESCO-AI-COMP-2026` | 规划校园服务时对照实际业务与评价改进。培训教师可按获取、深化、创造分层，用真实教学任务核查能力迁移。 |
| design_guidance | `KS-EDU-AI-GUIDANCE-2025` | 报道可定位中小学、职业院校及教师相关指引。引用细则时查对应原件，避免跨学段套用。 |
| product_pattern | `KS-EDU-DIGITAL-CASES-2026` | 先对照师资、设备和学生群体，再选可迁移的课堂做法。智慧教育平台 2.0 属历史发布信息。 |
| change_watch | “AI 教育三进战略” | 遇到这一提法时核对发文机构、原文与适用范围。没有依据时保留为待核说法。 |

### AI Transformation Horizon

| Axis | From -> toward | Non-negotiable product guard |
|---|---|---|
| learning | uniform content delivery -> teacher-governed adaptive tutoring, practice and feedback | age/stage suitability, learner agency, accessibility and clear AI identity are explicit |
| teaching | isolated content generation -> lesson/course/assessment copilot grounded in curriculum and evidence | teachers own pedagogy, final assessment and publication; generated material keeps source/version review |
| governance | lagging reports -> evidence-linked diagnosis and bounded service agents | grades, graduation, aid, discipline, mental health and official evaluation never become autonomous AI decisions |
| learning loop | clicks/time-on-task -> mastery, transfer, teacher workload, equity and harmful-error slices | AI engagement is not educational outcome; preserve appeal, correction and non-AI paths |

## First-Principles Domain Lens

Education IT product judgment starts from accountable learning, teaching,
student growth, service, research, and governance outcomes.

| Lens | Education Question | Acceptance Signal |
|---|---|---|
| Educational object | Which student, teacher, course, class, program, service case, research project, or indicator changes? | source system, owner, term/version, and role scope are explicit |
| Accountability | Which office, teacher, counselor, reviewer, or student owns the next action? | workflow task, deadline, evidence, and appeal/review path exist |
| Outcome evidence | What proves learning, teaching quality, service completion, research progress, or improvement? | assessment, portfolio, diagnosis, output, or service result is traceable |
| Policy boundary | Which school, provincial, national, accreditation, privacy, or customer rule applies? | rule source, version, applicability, and conflict handling are registered |
| AI boundary | Which recommendations stay non-binding and require human confirmation? | final grades, graduation, aid, discipline, mental-health, and evaluations keep human gates |

## Vocabulary

| Term | Meaning | Source of Truth |
|---|---|---|
| School / Campus | institution-level tenant and governance boundary | organization master |
| College / Department | teaching or administrative sub-organization | organization master |
| Program / Major | approved talent-training unit such as undergraduate/vocational major | academic affairs / program registry |
| Class Cohort | student administrative class or teaching class | student/academic master |
| Student | learner with identity, enrollment, study, service, and growth records | student master / academic affairs |
| Teacher | teaching staff with courses, workload, quality evaluation, and teaching resources | personnel + academic affairs |
| Course | curriculum unit with syllabus, offering, class schedule, resources, assessments | course registry |
| Teaching Class | concrete course offering for a term with teacher, students, time, room | teaching operation service |
| Training Plan | talent-cultivation plan including curriculum system, credits, outcomes | academic affairs / program committee |
| Program Group / Professional Group | vocational/professional cluster aligned to industry chain, job groups, courses, resources, and training base | program construction office |
| Graduation Requirement | outcome statement decomposed into indicators and supported by courses/assessments | OBE / accreditation evidence |
| Course Objective Achievement | calculated evidence that course objectives support graduation requirements and continuous improvement | achievement analysis system |
| Academic Status | enrollment, registration, leave, transfer, warning, graduation status | academic status service |
| Student Affairs Case | counselor/student-service process such as leave, aid, award, sanction, dorm, safety | student affairs service |
| One-Stop Student Community | physical/digital student service and education community integrating counselor, service, activity, network ideology, and growth support | student affairs office |
| Student Development Portfolio | longitudinal evidence for ideology, study, activity, practice, mental health, career, employment, and growth | student development platform |
| One-Stop Service | cross-department online process and service portal | process/workflow platform |
| Quality Diagnosis | goals, indicators, evidence, diagnosis, improvement, review | quality assurance/diagnosis platform |
| Teaching Quality Loop | teaching inspection, classroom observation, student evaluation, peer review, diagnosis, improvement, and re-evaluation | quality office |
| Smart Classroom Signal | classroom video/audio/interaction/attendance/device data | smart classroom platform |
| Research Project | proposal, approval, contract/task, budget, execution, inspection, acceptance, output, archive | research management platform |
| Research Output | paper, patent, software copyright, monograph, award, standard, project deliverable, achievement transformation | research output registry |
| Research Fund | budget, arrival, allocation, reimbursement, expenditure, adjustment, settlement | research/finance integration |
| Education Indicator | governed metric with caliber, source, owner, dimension, version | indicator registry / data platform |

## Aggregates and Entities

| Aggregate | Owns | Key States | Notes |
|---|---|---|---|
| Organization | school, college, department, role scope | active / merged / disabled | tenant and data-scope root |
| PersonIdentity | student/teacher/staff identity, account, role binding | active / frozen / left / archived | shared identity; avoid duplicate person records |
| StudentProfile | enrollment, cohort, academic status, growth tags, risk markers | enrolled / suspended / transferred / graduated / withdrawn | student master data with privacy controls |
| TeacherProfile | teaching roles, course assignments, workload, evaluation history | active / inactive / archived | joins personnel and academic affairs |
| ProgramMajor | major profile, professional group, outcomes, enrollment plan | draft / active / suspended / archived | supports vocational professional-group governance |
| TrainingPlan | course system, credits, outcomes, version, approval | draft / reviewing / published / revised / archived | published plan is versioned and referenced by students |
| ProgramConstructionPlan | program/group goals, standards, tasks, evidence, diagnosis, improvement | draft / executing / diagnosing / improved / archived | supports 双高, professional certification, audit evaluation, and annual construction |
| CurriculumStandard | syllabus, course objectives, content modules, assessment design, support matrix | draft / reviewing / published / revised / archived | connects course design, implementation, evaluation, and improvement |
| Course | syllabus, resources, knowledge points, assessment rules | draft / active / retired | course registry differs from term offering |
| TeachingClass | term offering, teacher, students, schedule, classroom | planned / scheduling / running / completed / closed | core academic operation aggregate |
| ExamAssessment | paper/question strategy, exam arrangement, score, appeal | draft / published / grading / released / archived | high-risk state requires audit |
| CourseObjectiveAchievement | course objective, graduation requirement support, assessment mapping, threshold, result, improvement | draft / mapped / calculated / reviewed / improved / archived | OBE evidence must be traceable to source score and assessment item |
| StudentAffairsCase | application, approval, evidence, result, notification | draft / submitted / processing / returned / approved / rejected / closed | many school workflows share this pattern |
| CounselingCase | counselor follow-up, interview, warning, referral, closure | open / following / referred / closed / archived | mental-health content has strict visibility |
| StudentCommunityActivity | one-stop community activity, participant, check-in, credit/points, evidence, feedback | planned / published / running / completed / archived | includes network ideology, growth, service, and activity operations |
| StudentDevelopmentPortfolio | student growth record, tags, warnings, services, activities, career evidence | active / frozen / archived | high sensitivity; student-visible and counselor-visible scopes differ |
| ClassroomEvaluation | classroom signal, rubric, evidence, result, appeal | pending / analyzing / reviewed / published / archived | AI analysis is suggestion/evidence, not final evaluation |
| TeachingQualityImprovement | issue, diagnosis, owner, action, deadline, evidence, review | created / assigned / improving / reviewed / closed / overdue | quality monitoring must close the improvement loop |
| SmartClassroomSpace | room/device/IoT/media/schedule/control/events | active / maintenance / disabled | device operation differs from teaching evidence ownership |
| ResearchProject | proposal, approval, task, budget, execution, inspection, acceptance, archive | draft / submitted / approved / executing / accepted / closed / terminated | project rules vary by fund source and level |
| ResearchFund | budget, arrival, allocation, reimbursement, expenditure, settlement | planned / arrived / allocated / spending / settled / frozen | requires finance integration and audit trail |
| ResearchOutput | paper/patent/award/standard/software/monograph/deliverable | draft / submitted / verified / published / transformed / archived | output attribution, duplicate check, and proof attachments are mandatory |
| ResearchIntegrityReview | ethics/integrity/conflict/IP review | pending / reviewing / passed / rejected / rectifying / archived | high-risk research compliance workflow |
| ServiceProcess | form, workflow instance, task, deadline, audit | draft / submitted / processing / returned / completed / cancelled | one-stop service and low-code workflows |
| DataResource | standard, master data, source system, API, quality rule | draft / active / deprecated | owned by data responsibility department |
| IndicatorReport | indicator snapshot, report template, analysis, release | draft / generated / reviewed / published / archived | generated reports must cite indicator versions |

## Domain Events

```yaml
events:
  StudentStatusChanged:
    payload: { student_id, old_status, new_status, reason, operator_id, effective_at }
  TeachingClassPublished:
    payload: { teaching_class_id, term_id, course_id, teacher_ids, student_count }
  CourseSelectionConfirmed:
    payload: { student_id, teaching_class_id, selection_batch, confirmed_at }
  ScoreReleased:
    payload: { exam_id, teaching_class_id, release_scope, released_by, released_at }
  StudentAffairsCaseSubmitted:
    payload: { case_id, case_type, student_id, submitter_id, submitted_at }
  StudentAffairsCaseReturned:
    payload: { case_id, node_id, return_reason, operator_id }
  CounselingRiskFlagged:
    payload: { student_id, risk_level, source_refs, reviewer_id, followup_required }
  ClassroomEvaluationReviewed:
    payload: { evaluation_id, teaching_class_id, reviewer_id, result, evidence_refs }
  TrainingPlanPublished:
    payload: { plan_id, program_id, version, effective_grade, approved_by }
  CurriculumStandardPublished:
    payload: { standard_id, course_id, version, outcome_matrix_version, effective_term }
  CourseObjectiveAchievementCalculated:
    payload: { achievement_id, course_id, teaching_class_id, assessment_refs, threshold, result, calculated_at }
  TeachingQualityIssueCreated:
    payload: { issue_id, source, course_id, teacher_id, evidence_refs, owner_id, deadline }
  TeachingQualityImprovementClosed:
    payload: { issue_id, reviewer_id, result, evidence_refs, closed_at }
  StudentCommunityActivityPublished:
    payload: { activity_id, organizer_id, target_scope, signup_rule, published_at }
  StudentDevelopmentRiskFlagged:
    payload: { student_id, risk_type, source_refs, visibility_scope, reviewer_id }
  ResearchProjectApproved:
    payload: { project_id, source_type, sponsor, pi_id, budget, start_at, end_at }
  ResearchFundArrived:
    payload: { fund_id, project_id, amount, source, arrival_at, finance_ref }
  ResearchOutputVerified:
    payload: { output_id, project_id, output_type, owner_ids, proof_refs, verified_by }
  ResearchIntegrityReviewCompleted:
    payload: { review_id, project_or_output_id, result, reviewer_id, evidence_refs }
  DataStandardActivated:
    payload: { standard_id, domain, owner_department, version, effective_at }
  IndicatorSnapshotFrozen:
    payload: { report_id, indicator_versions, cutoff_time, publisher_id }
```

## State Machines

**中文阅读提示**

**学籍管理**（入学、转学、休学、复学、student status、enrollment）：学籍状态、学习资格和历史记录分开；变更要明确生效时点及下游影响。

**考试成绩**（考试、分数、成绩单、grade、score、exam、成绩、academic grade、exam score、examination score）：原始成绩、审核、发布及更正分别描述，不能把暂存分数当正式结果。

```text
TrainingPlan: draft -> reviewing -> published -> revised -> archived
ProgramConstructionPlan: draft -> executing -> diagnosing -> improved -> archived
CurriculumStandard: draft -> reviewing -> published -> revised -> archived
TeachingClass: planned -> scheduling -> running -> completed -> closed
CourseSelection: available -> selected -> confirmed | dropped | waitlisted
ExamAssessment: draft -> published -> grading -> released -> archived
ScoreAppeal: submitted -> reviewing -> adjusted | rejected -> closed
CourseObjectiveAchievement: draft -> mapped -> calculated -> reviewed -> improved -> archived
StudentAffairsCase: draft -> submitted -> processing -> approved | rejected | returned
StudentAffairsCase: returned -> resubmitted -> processing
CounselingCase: open -> following -> referred | closed -> archived
StudentCommunityActivity: planned -> published -> running -> completed -> archived
StudentDevelopmentPortfolio: active -> frozen -> archived
ClassroomEvaluation: pending -> analyzing -> reviewed -> published | returned -> archived
TeachingQualityImprovement: created -> assigned -> improving -> reviewed -> closed | overdue
SmartClassroomSpace: active -> maintenance | disabled
ResearchProject: draft -> submitted -> approved -> executing -> accepted -> closed | terminated
ResearchFund: planned -> arrived -> allocated -> spending -> settled | frozen
ResearchOutput: draft -> submitted -> verified -> published | transformed -> archived
ResearchIntegrityReview: pending -> reviewing -> passed | rejected | rectifying -> archived
ServiceProcess: draft -> submitted -> processing -> returned | completed | cancelled
DataResource: draft -> pending_review -> active -> deprecated
IndicatorReport: draft -> generated -> reviewed -> published -> archived
```

State consistency:

| Business Concept | Source of Truth | Consumers | Consistency Need |
|---|---|---|---|
| student identity/status | student master / academic affairs | teaching, student affairs, finance, dorm, data BI | strong before official action |
| course offering and roster | teaching operation service | timetable, exam, classroom, learning platform | strong for selection/exam; eventual for analytics |
| grades and credits | exam/academic affairs | graduation audit, warning, scholarship, analytics | strong and auditable |
| student affairs result | workflow aggregate | student portal, counselor desk, BI, archives | human-confirmed |
| classroom evaluation result | teaching quality service | teacher improvement, quality report, leadership dashboard | reviewed before publishing |
| course objective achievement | OBE/achievement analysis service | certification, audit evaluation, program improvement, course improvement | traceable to source assessment and reviewed before official use |
| professional construction evidence | program construction platform | 双高/专业认证/audit evaluation/leadership dashboard | versioned evidence and owner-confirmed caliber |
| research project/fund/output | research management + finance + output registry | researcher desk, finance, audit, dashboard, external reporting | strong for fund/output verification; immutable after archive |
| indicator/report result | indicator registry + frozen snapshot | dashboard, report, external evaluation | immutable snapshot |

## Metric / Indicator Governance

**中文阅读提示**

**学习进度**（学时、学分、学习完成率、learning progress、completion）：学时、学分和完成率分别注明有效证据、周期、分母及重复学习的处理。

```yaml
indicator:
  id: EDU-IND-001
  name: string
  category: academic_affairs | student_affairs | teaching_quality | professional_construction | obe_achievement | employment | research | service | data_quality | smart_classroom
  caliber: string
  source: system_or_table_or_api
  dimensions: [school, college, program, grade, class, teacher, course, term, time]
  compute_type: count | distinct | sum | avg | ratio | score | distribution | trend
  owner: responsible_department
  version: semver
  status: draft | pending_review | active | deprecated
  quality_checks: [source_exists, owner_confirmed, dimension_join_valid, null_rate_threshold, duplicate_rule]
```

Rules:

- no active education indicator without caliber, source, owner department, dimensions, refresh frequency, and privacy level;
- official reports freeze indicator versions, source cutoff time, organization scope, and template version;
- cross-department data must record responsibility department: "who produces, who owns, who maintains";
- AI-generated data interpretation is a draft unless reviewed by the responsible office;
- student-level sensitive indicators must support aggregation, masking, and minimum-sample thresholds before display/export.

Common categories:

| Category | Examples |
|---|---|
| Academic affairs | course offering count, selection success rate, timetable conflict count, grade pass rate, credit completion |
| Student affairs | leave approval time, aid application completion, counseling follow-up, dorm issue closure, safety warning count |
| Teaching quality | classroom evaluation score, attendance, interaction frequency, objective achievement, evaluation-improvement closure |
| Professional construction | professional-group task progress, talent-training plan revision, industry alignment, course-resource standard coverage, evidence completeness |
| OBE / accreditation | graduation requirement support coverage, course-objective mapping completeness, achievement pass rate, improvement closure |
| Employment and growth | employment rate, major relevance, career guidance participation, certificate/competition achievements |
| Research | project approval rate, fund arrival/expenditure progress, output verification count, IP/achievement transformation, integrity review closure |
| One-stop service | service volume, completion rate, timeout rate, return rate, satisfaction |
| Data governance | data standard coverage, master-data duplicate rate, interface freshness, data-quality issue closure |

## AI Context Sources

| Context | Source | Freshness | Permission Scope | Risk |
|---|---|---|---|---|
| student basic/profile | student master / academic affairs | real-time/daily | own student, counselor scope, authorized office | identity/privacy leakage |
| course/teaching data | academic affairs, LMS, timetable, exam | real-time/term | teacher/class/college scope | wrong source affects grade/credit decisions |
| student affairs cases | workflow/student affairs systems | real-time | student owner, counselor, responsible office | sensitive award/aid/discipline exposure |
| counseling/mental-health notes | counseling system / counselor records | real-time/restricted | minimum necessary authorized staff | high sensitivity; AI cannot diagnose |
| classroom media/signals | smart classroom platform | streaming/eventual | course teacher, evaluator, quality office | biometric/video/audio privacy |
| policies and service guides | approved knowledge base /制度文件 | versioned | public or role-limited | outdated answer causes wrong procedure |
| OBE/accreditation evidence | training plan, curriculum standard, assessment mapping, achievement analysis | term/versioned | program leader, academic affairs, quality office | wrong mapping affects certification/audit evidence |
| professional construction evidence | program/group tasks, 双高 evidence, industry cooperation, resource assets | monthly/term | college/program/school leadership scope | overclaiming construction results |
| research project/fund/output | research management, finance, output/IP systems | real-time/monthly | PI, research office, finance/audit, authorized leader | fund/IP/confidential project leakage |
| data standards/indicators | data governance platform | versioned | data center + responsible office | misleading BI if caliber/source stale |
| employment and career data | employment system / third-party platform | daily/term | student/career office/college scope | consent and external data reliability |

## Content / Knowledge Assets

**中文阅读提示**

**培训档案**（培训记录、继续教育、training record、continuing education）：档案连接人员、课程、时间和有效学习证据，支持核对来源与留存。

| Asset Type | Examples | Tags | Quality Rule |
|---|---|---|---|
| policy/regulation | student handbook, teaching rules, academic status rules, aid policy | role, department, effective date | owner office review; versioned |
| service guide | one-stop service procedures, required materials, deadline, responsible office | service_type, audience, channel | must map to live process/form |
| training plan/course asset | talent-cultivation plan, syllabus, knowledge points, resources | program, grade, course, version | published version immutable |
| OBE/accreditation asset | graduation requirements, indicator points, support matrix, course objective mapping, achievement report | program, grade, course, term, version | mapping and calculation evidence traceable to assessment source |
| professional construction asset | 双高/professional-group task book, annual plan, evidence catalog, industry-research report, course-resource standard | program_group, task, owner, year | evidence must map to target, task, metric, owner, and review result |
| rubric/template | classroom evaluation rubric, teaching inspection checklist, diagnosis report template | scenario, evaluator, version | activation requires business owner |
| research asset | project guide, proposal, contract/task book, budget, ethics/integrity review, output proof, IP/transfer agreement | project_type, fund_source, PI, confidentiality | access by PI/research office/finance/audit scope; versioned |
| FAQ/AI knowledge | admissions FAQ, student affairs FAQ, academic affairs FAQ, IT support Q&A | source, audience, validity | cite source and freshness |
| indicator/report template | quality report, data-governance report, employment analysis | indicator_ids, scope, cutoff | frozen snapshot and traceable owner |
| workflow/form template | leave, award, aid, repair, certificate, approval forms | process_key, version, fields | field dictionary and approval path required |

## Core Workflows

**中文阅读提示**

**课程选课**（排课、选课、退课、课程、course、registration）：课程、班级和一次开课不是同一对象，核对容量、冲突和取消后的结果。

**补考重修**（补考、缓考、重修、retake、resit、补考成绩、重修成绩、retake grade、retake score、resit grade、resit score）需按适用规定、校规和有效的项目决定核对资格、次数、成绩取舍和生效范围，不能自行采用最高分或最新分。

### 补考成绩怎样进入毕业审核

**从错判追问。** 拿一笔“补考通过却仍缺学分”的记录，请教务处对照培养方案、课程认定和成绩单。是成绩没正式发布、课程对应错了，还是**毕业审核**没收到更正？若只有最后一步漏读，先修复同步，不改考试规则。再问补考后原成绩如何展示、学分能得几次，绩点和奖学金是否各有规定。

**按同一笔交接。** 假设本校该届方案规定原考或补考达到 60 分就满足这门课的要求，只计一次 2 学分。原考 58 分，老师在补考名单录入 60 分并暂存，此时仍缺 2 学分。教务按校规发布后，学生重开成绩单能见原考 58 和标注为补考的 60，审核员核对这项要求新增 2 学分。此例未决定绩点算法或整体毕业资格。

**换条件做回归。** 只把补考分改成 59，正式发布也不增学分。另从已通过的一笔按授权更正至 59，复核同一学生、培养方案和课程要求。若成绩单已更正而毕业审核仍显示 2 学分，交教务追查该笔并重核，避免凭旧数放行。再次同步不得重复加减，已签发的毕业结论按校方复核程序处理。

**复查效果。** 在可比的两次审核截止日，用已到同步期限、已发布补考成绩且应参加审核的学生与课程要求组合去重作分母。教务按原始记录和适用校规独立复算，比较改前改后漏认、误认各占多少，缺证待核单列。漏认下降但误认增加时，先查课程替代关系和重复给分。

**其他流程与交接结果**

| Workflow | Actors | Trigger | State Change | Success Result |
|---|---|---|---|---|
| academic term setup | academic affairs, college, teacher | new term preparation | teaching class planned -> published | course offerings, roster, timetable, exam basis established |
| course selection and adjustment | student, academic affairs, college | selection window opens | selected/waitlisted -> confirmed/dropped | student timetable and roster consistent |
| score release and appeal | teacher, academic affairs, student | grading completed | grading -> released; appeal -> closed | grades auditable; changes traceable |
| OBE achievement analysis | teacher, program leader, academic affairs, quality office | course/exam/assessment data available | mapped -> calculated -> reviewed -> improved | course objective and graduation requirement evidence traceable |
| professional-group construction | college, program leader, school leader, enterprise mentor | annual construction/task plan | executing -> diagnosing -> improved | 双高/professional/accreditation evidence and improvement closed |
| student affairs service | student/counselor/office | application submitted | submitted -> approved/rejected/returned | service result notified and archived |
| one-stop student community activity | student affairs, counselor, student organization | activity/service published | published -> running -> completed | participation, feedback, growth evidence, and network-ideology record archived |
| counseling/risk follow-up | counselor, student affairs, professional staff | risk signal or manual case | open -> following/referred/closed | follow-up evidence and privacy boundary recorded |
| classroom quality evaluation | teacher, evaluator, quality office | class observed or AI signal generated | analyzing -> reviewed -> published | reviewed result and improvement task produced |
| smart classroom operation | teacher, classroom admin, quality office | timetable or manual start | active/recording -> evidence generated -> archived | device, media, interaction, attendance, and classroom evidence traceable |
| training-plan revision | program leader, college, academic affairs | curriculum update | draft -> reviewing -> published | versioned plan applied to target grade |
| research project lifecycle | researcher/PI, research office, finance, ethics/integrity reviewer | call or project proposal | submitted -> approved -> executing -> accepted/closed | project, fund, output, compliance, and archive traceable |
| research output/IP transformation | researcher, research office, IP/technology-transfer office | output submitted or transfer opportunity | submitted -> verified -> published/transformed | attribution, proof, IP/contract, and reward basis recorded |
| one-stop service process | applicant, handler, approver | form/process submitted | submitted -> processing -> completed/returned | cross-department task closed with audit |
| data governance | data center, responsible office | standard/source integration | draft -> active/deprecated | master data, API, indicator, quality rules traceable |
| AI assistant answer/action | teacher/student/staff, AI assistant, responsible office | user asks / requests operation | draft answer/task -> human confirmed where consequential | answer cites source; action remains within permission |

## Role Path Patterns

| Role | Entry | Core Actions | Forbidden Actions | Exit |
|---|---|---|---|---|
| school leader | dashboard / data brain | inspect indicators, drill to college/program, assign follow-up | view unnecessary student-sensitive details | decision or follow-up task recorded |
| academic affairs office | academic affairs console | manage term, course, selection, exam, grade release, training plans | alter teacher/student data outside authority without audit | academic operation closed |
| student affairs office | student affairs console | manage aid/award/sanction/dorm/safety policies and cases | bypass counselor/professional review for sensitive cases | case result and archive |
| research office | research management console | manage project calls, approval, process checks, output verification, statistics | change PI/fund/output records without source proof and audit | research record archived or dashboard updated |
| finance/audit office | finance/research integration | review fund arrival, expenditure, reimbursement, settlement, audit evidence | decide academic output attribution or project acceptance | fund/audit status synchronized |
| counselor | counselor workbench/mobile | view own students, follow up warnings, submit/handle cases, record interviews | view other classes without authorization; AI-only crisis decision | follow-up completed or referred |
| teacher | teaching workbench | manage class resources, attendance, grading, feedback, improvement | view unrelated student affairs/mental data | teaching task completed |
| researcher / PI | research desk | submit project/output, track fund, upload evidence, request changes | view other PI confidential project/fund details | project/output/fund process advanced |
| student | portal/mobile/mini-program | apply services, check timetable/grades, learn, submit feedback, appeal | view other students or hidden evaluation data | service completed or progress visible |
| college/program leader | college dashboard | monitor program, teaching, students, quality tasks | change school-level standard without approval | improvement action closed |
| professional-group leader | program construction cockpit | manage professional-group tasks, curriculum/resource evidence, industry alignment | publish construction results without owner evidence | construction progress and diagnosis evidence updated |
| teaching quality office / evaluator | evaluation console/mobile | create/review evaluation, publish result, assign improvement | publish AI result without human review | quality evidence archived |
| data center/network office | data governance platform | manage standards, APIs, quality rules, identity, permissions | decide business caliber without owner office | data service active and monitored |
| IT administrator | system admin | configure tenant, org, roles, integrations, logs | access business content without audit/authorization | secure operation |

## UI / Mobile Patterns

- desktop patterns: dense lists with term/college/program/class filters, source labels, status-driven actions, evidence timeline, and drilldown from dashboard to object detail;
- mobile patterns: student/counselor/teacher task cards, service progress, timetable, approval, attendance, classroom evidence upload, weak-network drafts;
- one-stop service: service catalog -> form -> material check -> submit -> progress -> result/archive;
- dashboard/data brain: indicator caliber tooltip, source/freshness label, minimum-sample privacy guard, drill path, export audit;
- professional/OBE cockpit: goal tree -> task/evidence -> support matrix -> achievement result -> improvement item -> review closure;
- smart classroom: media/evidence preview, rubric scoring, AI suggestion side panel, human review button, appeal/history timeline;
- research management: call/project list, PI desk, fund ledger, output registry, integrity review, transformation/award evidence, dashboard drilldown;
- optional test identifier examples for existing automation: `nav-academic-affairs`, `nav-student-affairs`, `nav-research-management`, `nav-teaching-quality`, `nav-program-construction`, `nav-data-governance`, `tbl-course-selection`, `btn-submit-service`, `btn-return-case`, `btn-release-score`, `btn-calculate-achievement`, `btn-review-classroom-eval`, `btn-submit-research-project`, `badge-data-freshness`;
- role switch requirements: school leader, academic affairs, student affairs, research office, counselor, teacher, researcher/PI, student, quality office, data center/admin paths must be independently demoable when in scope.

## Policy / Privacy Constraints

**中文阅读提示**

**学生数据**（未成年人、教育数据、学生隐私、education data）：学生、教师、家长和管理人员的可见与可改范围分别核对，语言不决定适用法域。

- `KS-EDU-DATA-MANAGEMENT` 第 2、3 条针对教育部机关和经法律法规授权具有行政职能的直属事业单位履职取得的数据。高校自有数据能否共享，须另核本校权限、用途和所适用规定。
- KS-EDU-CLASSIFICATION-0661 (JY/T 0661—2025, effective 2026-02-18) applies to the stated education-data scope; it excludes state-secret data and directs health and other sector data to their applicable industry requirements. A campus location does not make every dataset ordinary education data.
- Distinguish authorized automatic practice feedback/objective scoring from official grades, credit, graduation or disciplinary decisions. The latter retain institutional authority and required review; do not add per-answer human approval to an already authorized low-risk exercise.

- Student personal, academic, financial-aid, counseling, health, dorm, employment, and disciplinary data follow least privilege, masking, retention, and audit rules.
- Mental-health and counseling AI can provide triage hints or conversation assistance only; diagnosis, crisis level, and intervention decision require authorized human/professional accountability.
- Official grades, credits, graduation eligibility, awards/aid/sanctions, and teacher evaluation conclusions remain within institutional decision authority and applicable review/audit rules. Explicitly authorized objective scoring or calculation does not require per-item human approval unless the applicable source or institutional policy requires it; disputes and exceptions need accountable review.
- Classroom audio/video/image use requires clear purpose, role access, retention period, and display/export control.
- Research project, fund, contract, IP, ethics/integrity, and transformation data require confidentiality level, owner, proof attachment, finance/audit boundary, and export approval.
- OBE/accreditation, 双高, and audit-evaluation evidence must distinguish draft analysis from official school evidence; published evidence is versioned and cannot be silently overwritten.
- Cross-system data integration must identify authoritative source, owner department, update frequency, conflict resolution, and rollback/reconciliation path.
- Data export, API opening, dashboard drilldown, and AI context retrieval must respect organization, role, student cohort/class, course, and department data scope.
- Test agents must use synthetic/shadow data and must not pollute student records, grades, service statistics, or official reports.
- Generated reports and official evaluation evidence must freeze source, indicator versions, template version, and cutoff time.

## Domain Test Scenarios

| Scenario | Role | Preconditions | Steps | Expected Domain Result |
|---|---|---|---|---|
| course selection conflict | student/academic affairs | selection window open; timetable conflict exists | select conflicting class -> confirm | conflict blocked or waitlisted; no inconsistent roster |
| score release with appeal | teacher/student/academic affairs | grades submitted | release -> student appeals -> review -> adjust/reject | score change audited; appeal closed |
| student leave process | student/counselor/office | student submits leave | submit -> counselor review -> office approve/return | service state visible; notifications and audit recorded |
| scholarship/aid review | student affairs/counselor | application submitted | review materials -> approve/reject/return | final result human-approved; sensitive fields masked |
| counseling risk follow-up | counselor | risk signal exists | create case -> follow-up -> refer/close | AI hint not final diagnosis; evidence and visibility restricted |
| classroom AI quality evaluation | evaluator/quality office | classroom signal analyzed | view AI evidence -> human review -> publish/return | reviewed result published; teacher can view scope-allowed evidence |
| OBE achievement recalculation | teacher/program leader | score source changed after achievement calculated | recalculate -> compare old/new -> review -> publish improvement | source version, threshold, result, and improvement item traceable |
| professional-group evidence review | program leader/school leader | annual 双高/professional construction evidence uploaded | submit evidence -> owner review -> diagnose gap -> close improvement | evidence maps to target/task/indicator/owner |
| training-plan version change | program leader/academic affairs | published plan exists | create revision -> approve -> publish | old students keep old version; target grade uses new version |
| course entitlement revocation | training operator/learner | learner activated a licensed course | revoke entitlement -> inspect active learning -> notify/retain evidence | new access is blocked by rule; completed/active learning evidence and the assigned course version remain traceable |
| research project fund lifecycle | PI/research office/finance | project approved; fund arrives | register arrival -> allocate -> reimburse -> settle | fund state consistent with project and finance audit |
| research output duplicate/confidential check | researcher/research office | output submitted | verify proof -> check duplicate/confidentiality -> publish/archive | output attribution and visibility controlled |
| data standard activation | data center/owner office | new data standard drafted | owner review -> activate -> monitor quality | source owner and quality rules traceable |
| AI policy Q&A stale source | teacher/student | policy knowledge has old and new versions | ask question -> answer cites source | answer uses effective version or refuses with update warning |
| dashboard privacy threshold | school leader | small sample group exists | drill into sensitive student indicator | aggregate shown; student-level detail hidden without authority |

## Cross-Domain Requirement Patterns

- `PAT-VERSION-COMPATIBILITY-001`: training plans, courses, assessment templates and published evidence bind immutable versions; current learners and historical results do not silently switch.
- `PAT-LONG-RUNNING-JOB-001`: media conversion, bulk enrollment, course export and learning-index rebuild expose real progress, retry and partial-result rules.
- `PAT-METRIC-CALIBER-001`: credits, learning time, achievement rates and completion indicators remain reproducible across pages, exports and acceptance.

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
- [ ] Academic affairs, student affairs, research management, teaching quality, professional construction, one-stop service, data governance, and AI assistant boundaries are explicit when relevant.
- [ ] Student, teacher, course, teaching class, score, service case, classroom evaluation, OBE achievement, research project/fund/output, data resource, and indicator lifecycles are defined.
- [ ] Authoritative source, owner department, freshness, and conflict-resolution rule are named for cross-system data.
- [ ] Sensitive student and classroom data are masked, scoped, retained, and audited.
- [ ] Research fund, contract, IP, ethics/integrity, and confidential output data are scoped, versioned, retained, and audited.
- [ ] Professional construction, accreditation, and audit-evaluation evidence maps target -> task -> indicator -> owner -> evidence -> improvement.
- [ ] AI outputs show sources, freshness and uncertainty and cannot finalize high-stakes educational decisions.
- [ ] Mobile/student/teacher/counselor paths include weak-network, notification, and permission behavior where in scope.
- [ ] Every dashboard/report metric has caliber, source, dimension, owner, version, and acceptance evidence.
