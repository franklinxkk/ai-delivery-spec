#!/usr/bin/env python3
"""Token-free final gate for requirement, PRD, and static prototype artifacts.

The gate is deliberately a goalkeeper, not an author: it reads each supplied
artifact once, reports precise contract gaps, and never generates or fixes
requirements. Browser walkthroughs remain explicit acceptance evidence rather
than a hidden default dependency of this static gate.
"""

from __future__ import annotations

import argparse
import csv
import io
from decimal import Decimal, InvalidOperation
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
from collections import Counter
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlsplit

from cli_support import validation_environment, dependency_message, shell_command, input_error_detail, InputReadError, read_utf8_input

try:
    import yaml
    from jsonschema import Draft202012Validator, FormatChecker
except ModuleNotFoundError as exc:  # pragma: no cover - exercised in a clean environment
    missing = getattr(exc, "name", "PyYAML/jsonschema")
    english_startup = any(value == "en-US" for value in sys.argv)
    message = dependency_message(getattr(exc, "name", "PyYAML/jsonschema"), "en-US" in sys.argv)
    print(message, file=sys.stderr)
    raise SystemExit(4) from exc

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8")

SCRIPT_DIR = Path(__file__).resolve().parent
VALIDATOR_DIR = SCRIPT_DIR / "validators"
if str(VALIDATOR_DIR) not in sys.path:
    sys.path.insert(0, str(VALIDATOR_DIR))

from scan_prototype_css import MIN_FONT_PX, scan as scan_prototype_css
from validate_acceptance_run import execution_environment, acceptance_results, summarize_acceptance_claims
LEVELS = ("L0", "L1", "L2", "L3", "L4")  # Legacy specialized-tool compatibility only.
from validators.validate_prd_semantics import run_semantic_checks
from requirement_contract import SEMANTIC_REVIEW_GUIDANCE, semantic_review_guidance
from gate_handoff_checks import HandoffChecks
from gate_prd_checks import PRDChecks
from gate_prototype_checks import PrototypeChecks, _balanced_javascript


ROOT = SCRIPT_DIR.parent
REGISTER_SCHEMA = ROOT / "schemas" / "requirement-register.schema.json"
INTAKE_SCHEMA = ROOT / "schemas" / "requirement-intake.schema.json"
HANDOFF_SCHEMA = ROOT / "schemas" / "agent-handoff.schema.json"
STATUSES = {
    0: "PASS",
    1: "REVIEW_COMPLETE_WITH_GAPS",
    2: "BLOCKED",
    3: "BLOCKED_BY_P0_UNKNOWN",
}
from stage_contract import GOVERNED_INDEX
STAGE_ORDER = GOVERNED_INDEX

NOT_PROVEN_BY_STATIC_GATE = (
    "业务与领域规则已经客户或权威来源确认",
    "原型在真实浏览器中的交互、视觉、可访问性与多端适配",
    "视觉权威与视觉锁已经确认（存量基线、绿地默认或 DEC-AESTHETIC-*）",
    "代码实现、数据迁移、安全、性能、部署与运行稳定性",
    "验收用例已经实际执行并形成签认证据",
)
NOT_PROVEN_BY_STATIC_GATE_EN = (
    "customer or authoritative-source confirmation of business and domain rules",
    "prototype interaction, visual quality, accessibility and responsive behavior in a real browser",
    "confirmed visual authority and visual lock (existing baseline, greenfield default or DEC-AESTHETIC-*)",
    "implementation, data migration, security, performance, deployment and runtime stability",
    "executed acceptance cases with signed evidence",
)


def not_proven_for(gate: "Gate", language: str = "zh-CN") -> list[str]:
    """Keep static-gate boundaries honest while closing claims backed by valid ARUN evidence."""
    english = language.casefold().startswith("en")
    items = list(NOT_PROVEN_BY_STATIC_GATE_EN if english else NOT_PROVEN_BY_STATIC_GATE)
    if gate.metrics.get("static_report", {}).get("applied"):
        return [items[0], "The stated purpose, report figures, metric definitions, final rendering and generation workflow"
                if english else "用途依据的内容、报告数值和口径、最终呈现及生成流程仍须核对", items[4]]
    if gate.metrics.get("prototype_browser_evidence"):
        items.remove(NOT_PROVEN_BY_STATIC_GATE_EN[1] if english else NOT_PROVEN_BY_STATIC_GATE[1])
        items.append(
            "A browser ARUN is declared with resolvable references; this command does not independently reproduce interactions or authenticate the record"
            if english else
            "已提供浏览器 ARUN 声明及可解析引用；本命令未独立重现交互或认证记录，视觉、可访问性与多端适配仍需实际验证"
        )
    if gate.metrics.get("acceptance_run_conclusive"):
        items.remove(NOT_PROVEN_BY_STATIC_GATE_EN[4] if english else NOT_PROVEN_BY_STATIC_GATE[4])
        items.append(
            "The supplied ARUN declares execution and sign-off with resolvable references; execution and signer authenticity have not been independently verified"
            if english else
            "已提供 ARUN 的执行/签收声明及可解析引用；本命令未独立核实执行与签署真实性，记录外验收范围也未证明"
        )
    if gate.metrics.get("acceptance_receipt_scope"):
        items.append("Check the receipt against the actual object and action in acceptance_receipt_scope." if english else
                     "按 acceptance_receipt_scope 回查原件的对象与动作。编号差异是复核线索，摘要匹配不证明内容正确。")
    for row in gate.metrics.get("acceptance_outstanding", []):
        label = "Acceptance not established" if english else "尚未证实接受"
        items.append(f"{label} · {row['baseline']} / {row['ac']} · " + ", ".join(row["records"]))
    unbound = gate.metrics.get("acceptance_unbound_runs")
    if unbound:
        items.append(("No PRD comparison for these records: " if english else "以下记录未与当前规格比对：") + ", ".join(unbound))
    for path, pairs in gate.metrics.get("acceptance_unchecked_pairs", {}).items():
        note = ("No explicit mapping located. Check these AC/requirement pairs against the specification"
                if english else "未定位到明确的机器映射，未核对以下验收条件与需求的对应关系，请对照原规格确认")
        items.append(f"{note} ({Path(path).name}) " + ", ".join(pairs))
    return items


@dataclass(frozen=True)
class Finding:
    severity: str
    code: str
    artifact: str
    message: str
    ref: str = ""
    cause: str = ""
    how_to_fix: str = ""
    repair_example: str = ""
    affected_consumers: tuple[str, ...] = ()
    related_refs: tuple[str, ...] = ()
    binding_source_refs: tuple[str, ...] = ()
    message_en: str = ""


FINDING_GUIDANCE: dict[str, tuple[str, str]] = {
    "PRD-FRONTMATTER": ("PRD 的 YAML 元数据语法有误，尚未完成该输入的内容检查。", "按技术明细的行列检查括号、引号、缩进及结束分隔线；只修语法，不补写或改写业务规则。"),
    "PRD-PENDING-EXECUTION": (
        "同一处既写业务选择待确认，又要求确认前按默认值执行，实施依据可能互相冲突。",
        "按 ref 核对原句及授权来源。已有临时方案授权就注明来源并同步待决范围；否则取消依赖未决选择的执行承诺。反例和概念验证不应写成正式执行规则。",
    ),
    "PROTO-INLINE-NATIVE-COLLISION": (
        "ref 所列内联处理器名称可能先解析为控件或 document 的原生成员，入口未必能调用应用函数。",
        "从 ref 的行列、事件与处理器定位真实控件并实际点击验证；如冲突，改用指向应用函数的显式命名空间或事件监听器，再核对预期结果。只检查可定位的 DOM 及直接 HTML 写入字面量，不证明全部动态交互正确。",
    ),
    "PROTO-NO-DOMAIN-STATE": (
        "已声明的业务写入/转换缺少可识别的静态变化线索，不是所有原型都必须持久写入。",
        "按 ref 回到对应语义及来源核对实际结果。只读筛选/详情不需加写功能或技术字段；外部、动态实现保持待验证。此检查不消费写入运行证据，不能用评审面板可见性记录代替。",
    ),
    "PROTO-TRANSIENT-ONLY": (
        "静态只识别到短暂反馈，尚不能确定动作是否兑现需求中的结果。",
        "就地核对动作的可见结果；提示本身足够时说明适用范围，确需业务写入时检查实际变化和后续读取。不要把成功提示当成写入证据，也不要为只读功能新增持久化。",
    ),
    "SPEC-OPEN-DECISION": ("这项业务选择还没定，依赖它的行为不能按猜测实现。", "查看该 UNK 的影响范围与阻断阶段，找到所需来源或有权决定；不影响的部分可以继续，不必重写整份文档。"),
    "SPEC-CONTENT": ("正文中可能还有两种不同的业务理解。", "先读指出的原句及其规则引用，核实是否已有答案；确有缺口才补决定，不要只添加一条评阅通过记录。"),
    "SPEC-SEMANTIC-NOT-PROVEN": ("现有记录还不能证明这部分业务规则已被复核。", "按提示范围核对来源和关键反例，记录实际评阅结果；尚未评阅就保持缺口，不能补写虚构的通过。"),
    "SPEC-REVIEW-LOCATION": ("工具未定位到这部分内容，不等于作者没有写。", "先在原文定位相应目标、行为或验收；可在已有内容处加 ADS 标记帮助定位，无须增加同义章节。"),
    "SPEC-EMPTY-SECTION": ("匹配的标题、列或验收标签内尚未定位到正文。", "先核对原文、子章节及提取层级；确实为空才原处补内容，已有内容则修定位，不复制章节或编造规则。"),
    "ACCEPTANCE-NO-EXECUTION": ("接受结论没有任何已执行项支持。", "保留 pending，实际执行后记录结果和证据；把项目改成可选不能替代执行。"),
    "ACCEPTANCE-RESULT-MISSING": ("失败或阻塞只有标签，没有实际结果。", "填写观察到的失败结果或不能执行的原因；不要把未执行改成通过。"),
    "ACCEPTANCE-DUPLICATE-RUN": ("多个文件声明同一验收运行编号，记录身份不明确。", "核对引用的是哪次真实执行；同一次执行只提供权威记录，不同执行使用不同编号并同步引用。"),
    "ACCEPTANCE-BASELINE-MAPPING": ("记录中的验收条件与需求不符合规格中的明确对应关系。", "对照所列验收项和规格关联，核实当时实际执行的需求。范围改变时请保留原记录并复验。"),
    "ACCEPTANCE-BASELINE-REQ": ("验收记录引用的需求在本次规格中没有定义。", "核对记录中的需求编号及所选规格。范围外说明和引用不能代替定义。"),
    "ACCEPTANCE-BASELINE-AC": ("验收记录引用的验收条件在本次规格中没有定义。", "核对记录中的验收编号及所选规格，按真实场景修正引用。"),
    "ACCEPTANCE-BASELINE-HASH": ("验收记录缺少规格摘要或摘要与本次内容不一致。", "找回执行时的规格及记录核实适用性，不能用新摘要覆盖历史证据。"),
    "GATE-MISSING-INPUT": (
        "所选门禁缺少必需输入。",
        "按 finding 指示补充对应的 --requirement、--prd、--prototype、--inventory 或 --manifest 参数。",
    ),
    "GATE-NOT-FILE": (
        "输入路径不是可读文件。",
        "修正路径并确认文件存在，然后重跑同一命令。",
    ),
    "GATE-INPUT-FORMAT": (
        "本工具读取文本工件，尚未检查这个二进制或 Office 输入的内容。",
        "保留原件，另存与原件对应的 UTF-8 文本投影；PRD 用 Markdown、原型用 HTML、结构化输入用 YAML/JSON。以投影重跑，Word 图片、表格与排版仍须核对原件并渲染。",
    ),
    "GATE-INPUT-ENCODING": (
        "输入无法按 UTF-8 文本读取，尚未检查其中的业务内容。",
        "核实原格式与编码，保留原件并另存 UTF-8 文本副本后重跑；不要只改扩展名或用忽略解码错误得到的缺字文本。",
    ),
    "GATE-INPUT-READ": (
        "输入文件读取失败，尚未检查其中的业务内容。",
        "按所示路径核对文件存在、类型与读取权限，恢复可读后重跑原命令。",
    ),
    "REQ-PARSE": (
        "需求登记文件不是可读的 UTF-8 YAML。",
        "该 profile 只接收 YAML 需求登记册：修复 YAML 缩进、引号或编码；"
        "若输入是 Markdown 需求卡/PRD，请改用 --profile prd --prd <文件>。",
    ),
    "REQ-FORMAT": (
        "requirement profile 读取 YAML 需求登记册；当前输入是 Markdown。",
        "保留 Markdown 内容，改用 --profile prd --prd <文件>，再重跑检查。",
    ),
    "REQ-SCHEMA": (
        "需求登记文件不符合 JSON Schema。",
        "按 finding.ref 定位字段，并参考 requirement-register-template.yaml 修复结构。",
    ),
    "INTAKE-SCHEMA": (
        "输入是单条需求 intake 卡，但不符合 intake 合同；登记册与 intake 卡是两种不同工件。",
        "按 finding.ref 定位字段，参考 requirement-intake-template.yaml 补齐 intake 字段；"
        "若要提交多条需求登记册，改用 requirement-register-template.yaml 并提供 requirements 列表。",
    ),
    "PROTO-DEMO-SCAFFOLDING-VISIBLE": (
        "原型可见文本残留验收演示脚手架，会被客户误读为产品功能。",
        "删除 finding.ref 指示的演示文案（验收场景/验收样本/E2E CONSOLE/体验身份/继承预览等），只保留真实业务内容。",
    ),
    "PROTO-VISIBLE-COMPARISON-UNESCAPED": (
        "可见规则中的比较符未安全编码，浏览器会把部分公式误解析为标签并吞掉文字。",
        "把正文中的 < 和 > 分别写为 &lt; 和 &gt;，或通过 textContent 安全写入；随后在浏览器中逐字核对 PRD 规则。",
    ),
    "PROTO-CSS-UNREADABLE-TYPE-SCALE": (
        f"字号声明低于原型检查阈值 {MIN_FONT_PX:g}px。实际显示大小需在浏览器确认。",
        "按 ref 找到文字，在目标视口核对生效样式和计算字号。若确实过小，改用项目的正文字号，再复查显示效果。",
    ),
    "PROTO-CSS-IMPORTANT-POLLUTION": (
        "!important 表明级联覆盖；静态声明本身不能证明功能或可用性损坏。",
        "按 ref 核对命中元素、覆盖范围及默认、错误、焦点、隐藏状态；保留合理覆盖，只修有证据的干扰，并记录浏览器结果。",
    ),
    "PROTO-NESTED-PRODUCT-IFRAME": (
        "原型用本地 iframe 嵌套另一个 HTML 页面，静态门禁无法证明嵌套页的交互合同。",
        "把嵌套页内容并入当前原型的 page-VIEW-* 结构，或作为独立原型文件一并提交门禁。",
    ),
    "PROTO-IFRAME-UNSAFE-SCHEME": (
        "iframe 使用 data/javascript/file 等不可审计或可执行的高风险地址。",
        "移除该 iframe；外部系统只允许 HTTPS，并按远程集成合同声明 INT-*、降级和浏览器安全属性。",
    ),
    "PROTO-INSECURE-REMOTE-IFRAME": (
        "远程 iframe 使用明文 HTTP，传输内容和凭据边界不可接受。",
        "改用 HTTPS；若对方不支持 HTTPS，移除嵌入并设计明确的外部跳转或降级路径。",
    ),
    "PROTO-REMOTE-IFRAME-UNDECLARED": (
        "远程 iframe 没有声明集成归属、失败降级和最小浏览器安全边界。",
        "补齐 data-integration-ref=INT-*、data-fallback、title、sandbox 和 referrerpolicy；L2+ 缺任一项均阻断。",
    ),
    "PROTO-REMOTE-IFRAME-UNVERIFIED": (
        "远程 iframe 的静态合同完整，但门禁无法证明外部内容、登录态、网络可达性和运行时交互。",
        "在目标网络和角色登录态下执行浏览器 ARUN-*，记录成功、失败降级和证据；静态 GAP 不得冒充已验收。",
    ),
    "PRD-STATE-SEMANTIC-POLLUTION": (
        "状态机表的当前状态/下一状态列写入了 API/FLD/ACT 等工程 ID，状态语义被污染。",
        "状态列只写业务状态名（如 draft、active）；工程 ID 移回动作/规则/接口列或附录。",
    ),
    "RESULT-INPUT": ("无法比对本次结果。", "提供两个不同的 UTF-8 文件。CSV 逐行比对，JSON 须为数组或对象且键唯一。"),
    "RESULT-MISMATCH": ("实读与预期不同。", "核对首次不同的位置和两侧数量，回到原决定与实际输出排查，保留原例复跑。"),
    "PRD-DUPLICATE-STABLE-ID-DEFINITION": (
        "同一个稳定 ID 在一个或多个权威定义表中被重复定义，开发与测试无法判断哪一行生效。",
        "只保留一处定义；其他位置改为引用，确属不同对象时分配新的稳定 ID。",
    ),
    "PRD-DANGLING-REF": (
        "正文引用了全文没有定义位的稳定 ID，按 ID 追溯会断链。",
        "在标题、表格首列、列表项或 ID（…）注解中补该 ID 的定义位；若为笔误则修正引用。",
    ),
    "PRD-ID-PREFIX-COLLISION": (
        "截断式 ID 生成规则作用到同文档 code 枚举后多对一，生成的关联号不再唯一。",
        "改用完整 code 或保证截断后唯一；按 finding 给出的碰撞组逐一核对。",
    ),
    "PRD-STATE-COUNT-MISMATCH": (
        "文中“N 态”措辞与对应 STM-* 状态机表覆盖的状态数不一致。",
        "同步措辞或状态机表，使二者一致。",
    ),
    "PRD-GUARD-CONTRADICTION": (
        "同一动作的许可状态集与守卫拒绝状态集显式互斥，其余状态可能得到相反结论。",
        "对齐规则与守卫的状态集合，明确允许、拒绝和非法转换结果。",
    ),
    "PRD-ENUM-NOT-DEFINED": (
        "基数表述与枚举数量不符，或枚举值在状态机/规则中没有语义定义。",
        "同步基数与枚举清单，并为每个业务枚举值补状态机或规则语义。",
    ),
    "PRD-NO-FRONTMATTER": (
        "当前结构检查未定位所需声明；这不说明原始文档无效。",
        "保留现有交付格式；只为这项结构检查提供核对后的文本/必要声明，正文可用 PRD gate，Word/PDF 另查版式。",
    ),
    "HANDOFF-EMPTY-READY": ("已声明可开工，但没有实际工作范围。", "引用现有模块及验收形成工作包，或保留 draft；不要填空标签。"),
    "HANDOFF-READY-PLACEHOLDER": ("可开工交接仍有占位内容。", "按位置补真实范围、接收责任或引用；未定部分保持草稿。"),
    "HANDOFF-BINDING-TERM-MISSING": (
        "PRD 声明的绑定词没有同时出现在 PRD 正文和原型可见文本中，跨端用词不一致。",
        "让 finding.ref 指示的绑定词原样出现在 PRD 正文和原型可见文案中，或在评审后收窄 binding_terms 声明。",
    ),
    "HANDOFF-PROTOTYPE-ACTION-NOT-IN-PRD": (
        "原型暴露了 PRD 基线未定义的产品动作，开发无法判断它是正式需求还是演示行为。",
        "在 PRD 定义该 ACT-* 的角色、前置、结果、失败恢复和验收；若只是评审界面行为，改用 UIACT-*。",
    ),
    "HANDOFF-PROTOTYPE-FIELD-NOT-IN-PRD": (
        "原型字段没有对应的 PRD 字段合同，后端、前端和测试缺少同一口径。",
        "在 PRD 字段表定义该 FLD-* 的来源、类型、必填、权限、校验和敏感级别，或从原型移除。",
    ),
    "HANDOFF-PROTOTYPE-METRIC-NOT-IN-PRD": (
        "原型指标没有对应的 PRD 口径，展示值无法可靠实现或验收。",
        "在 PRD 定义该 METRIC-* 的业务含义、分子分母、范围、时间窗、去重、刷新、空值和数据权威。",
    ),
    "PRD-CONFIRMED-OPEN-UNKNOWN-CONFLICT": (
        "同一主题同时登记为已确认决策和未关闭未知项，基线语义自相矛盾。",
        "二选一：关闭对应 UNK-* 并同步 open_p0_unknown_ids，或撤回该决策条目并重新登记为开放未知项。",
    ),
    "PRD-UNKNOWN-METADATA-DRIFT": (
        "同一未知项在已定位的两处声明中存在字段冲突，可能涉及正文表之间或 frontmatter 与正文。",
        "按消息中的来源、行号及字段核对有效决定；只修实际冲突，不新增第二套声明。",
    ),
    "SPEC-UNKNOWN-STATUS-UNLOCATED": ("解析器无法定位已有未知项的状态。", "检查指出的正文行与列含义；保留 GAP，不能据此认为作者未写或未知项已关闭。"),
    "PROTO-DYNAMIC-DECLARATIONS": ("发现 JS 动态声明候选，但尚无对应模板或 DOM 绑定证据。", "按候选 ID 核对渲染、口径及交互；补同源绑定或实际浏览器证据，不删除候选来消除 GAP。"),
    "PRD-DUPLICATE-UNKNOWN-DEFINITION": (
        "同一 UNK-* 在权威未知项清单中重复定义，可能产生不同责任、优先级或阻断结论。",
        "只保留一条结构化未知项记录；正文、评审态和 handoff 只引用该 ID。",
    ),
    "PRD-CONFIRMED-DECISION-CONFLICT": ("同一范围内已有互斥的确认决定。", "核对原件、对象和适用时间，不能按行序覆盖。"),
    "PRD-DECISION-SOURCE-UNVERIFIED": ("未能核对决定来源或所引条款。", "回查原件是否可达、条款及批复内容，保留已确认和未核的区别。"),
    "PRD-CONFIRMED-DECISION-NO-AUTHORITY": (
        "已确认 DEC-* 没有具名决策人或可复核权威来源。",
        "补充用户/责任人确认或 SRC/EVD 证据；模型推断、竞品做法和原型观察保持待确认。",
    ),
    "PRD-AC-NOT-FALSIFIABLE": (
        "AC-* 缺少可执行的双结果、反例或证据，无法独立验收。",
        "补齐前提、动作/输入、可见结果、领域结果、负向/边界路径和证据；删除“功能正常”等空结论。",
    ),
    "PRD-REPRESENTATION-GAP": (
        "错误或追踪值没有说明其承载方式，容易被误做成持久业务字段。",
        "明确它是业务持久字段、瞬时响应、审计日志或计算投影；未知时登记 UNK-REPRESENTATION-*。",
    ),
    "HANDOFF-AESTHETIC-UNDECIDED": (
        "L3/L4 交接没有声明视觉权威与视觉锁，跨页面风格可能漂移。",
        "存量小迭代记录 visual_authority=existing；绿地记录 greenfield_default；品牌化方案可引用 DEC-AESTHETIC-*，并提供 design_lock_ref。",
    ),
    "HANDOFF-STEP-NOT-IN-PRD": (
        "implementation_step_refs 引用了 PRD 中不存在的 STEP-*，交接包无法回到权威基线。",
        "删除幽灵引用或在 PRD 中补齐经评审的 STEP-* 实施卡，再同步 manifest 与工作包。",
    ),
    "HANDOFF-PACKET-STEP-MISSING": (
        "manifest 声明了 STEP-*，但工作包正文没有该步骤，Coding Agent 无法取得实施语义。",
        "在对应 packet 正文显式引用 STEP-* 并保留其入口、处理、守卫、结果、恢复和验收语义。",
    ),
    "HANDOFF-STEP-INCOMPLETE": (
        "PRD 的实施步骤卡缺少可独立实现和验收的核心语义。",
        "按 finding.message 补缺失字段；确实无事件、无状态变化或无需恢复时也要显式写“无”及责任边界。",
    ),
    "HANDOFF-STEP-CONTRACT-MISSING": (
        "交接状态已声明开发就绪，但 packet 没有 implementation_step_refs。",
        "为每个开发就绪 packet 列出其实现的 STEP-*；若尚未形成完整实施卡，降回 review_ready。",
    ),
    "HANDOFF-PRD-STEP-NOT-PACKETED": (
        "PRD 已定义实施步骤，但开发就绪交接包没有覆盖全部步骤。",
        "把 finding.ref 对应 STEP-* 分配到一个明确 owner 的 packet，或经评审从本次范围移除并重建基线。",
    ),
    "STAGE0-DISPOSITION-MISSING": (
        "Stage 0 台账的页面类条目缺少 disposition，存量页面处置方式未定。",
        "为该条目补 disposition：adopt_page / inherit_layout / rebuild_interaction / reuse_component / discard。",
    ),
    "STAGE0-LEGACY-INVENTORY": (
        "Stage 0 台账仍是旧版按 roles/views/actions 等分栏保存的结构，缺少当前逐项审计合同。",
        "将旧分栏逐项迁入 items；每项补齐 type、source_ref、source_location、classification，推断项再绑定有 owner 的 RBATCH-*。",
    ),
    "STAGE0-PLACEHOLDER": (
        "Stage 0 文件仍是未填写模板，模板结构不能证明真实页面、动作、状态或来源已经盘点。",
        "把花括号、待指定和全零 hash 替换为真实来源事实，无法确认的内容登记有 owner 的 UNK-*。",
    ),
    "STAGE0-REACHABILITY-NOT-DECLARED": (
        "Stage 0 已发现核心动作或处理器，但还没有结构化盘点关键链可达性。",
        "旧台账可继续使用；只为本轮关键链补 critical_chains，按来源记录处理器、输出、下一入口/守卫与恢复路径，未知登记 UNK-*。",
    ),
    "STAGE0-CHAIN-CONTRACT-INVALID": (
        "关键链结构不完整，无法审计动作到下一入口的真实可达性。",
        "按 stage0 模板补齐当前链的 action、processing、四类输出、next entry/guard、reachability、来源和 break_refs，不得发明目标规则。",
    ),
    "STAGE0-CHAIN-REACHABILITY-CONTRADICTION": (
        "链路声明可达或终止，但处理器、输出、下一入口/守卫仍缺失或未知。",
        "以来源事实修正 reachability；不能确认时改为 unknown/broken，并登记有 owner 的断裂记录。",
    ),
    "STAGE0-CHAIN-REF-TYPE-MISMATCH": (
        "关键链引用存在但对象类型不匹配，无法证明 action、处理器或输出维度。",
        "让 action_ref 指向 action，processing_refs 指向 handler/system_process/process，并把对象、状态、版本、身份分别引用到对应盘点项。",
    ),
    "STAGE0-CHAIN-UNRESOLVED-UNTRACKED": (
        "关键链存在缺失或未知，却没有进入断裂清单。",
        "建立 INV-BREAK-* 并从 link/recovery 和 chain.break_refs 回链；unknown 断裂再绑定 P0 UNK-*、owner 与 blocks_stage。",
    ),
    "STAGE0-EMPTY-BREAK-REGISTER": (
        "关键链仍有未评估、缺失、未知或断裂，但断裂清单为空。",
        "补充来源化 INV-BREAK-*；只有所有声明链均已评估且各 link/recovery 有证据可达或明确不适用时才允许空清单。",
    ),
    "STAGE0-RECOVERY-CONTRACT-INCOMPLETE": (
        "关键链没有分别盘点失败、退回、重试和补偿路径。",
        "按来源把四类路径标为 observed/broken/unknown/not_applicable；未知不能写成无需求，不适用须说明理由。",
    ),
    "STAGE0-CRITICAL-BREAK-NOT-OWNED": (
        "关键链未知断裂没有责任人和阻断边界。",
        "为 unknown 断裂登记 UNK-*、P0、owner 和 blocks_stage；Stage 0 只记录未知，不替 owner 决定目标规则。",
    ),
    "PRD-STRUCTURE": (
        "文档虽然包含标题或关键词，但没有可验证的统一 PRD 结构。",
        "按统一 PRD 模板补齐真实业务叙述或工程附录，不要复制空标题。",
    ),
    "PRD-TOO-THIN": (
        "当前交付等级所需的页面、规则或验收细节不足。",
        "补齐适用合同，不要用空标题或关键词填充。",
    ),
    "PRD-LANGUAGE-DRIFT": (
        "文档结构语言与声明的用户语言不一致，会直接降低评审与开发可读性。",
        "按 frontmatter document_language 统一 H1/H2/H3、正文、表头与测试叙述；ID、代码、API/字段名和专名保持原样。",
    ),
    "PRD-MODULE-SLICE-INCOMPLETE": (
        "模块规格被拆散或缺少实现/测试所需的本地闭环。",
        "在对应 MOD-* 章节就近补齐目标、主/异常路径、页面动作、字段权限、规则状态、指标、恢复、验收和未知项。",
    ),
    "PROTO-NO-PAGE-ANCHOR": (
        "原型缺少可追溯、可测试的稳定页面标识。",
        "为每个页面根节点增加唯一 data-testid=\"page-VIEW-*\"。",
    ),
    "PROTO-NO-REGION-ANCHOR": (
        "复杂原型没有把页面布局拆成可追溯、可测试的业务区域。",
        "为复合页、组装器、门户或多视图原型的关键区域增加唯一 data-testid=\"region-REG-*\"。",
    ),
    "PROTO-BROWSER-EVIDENCE-MISSING": (
        "L3/L4 静态契约已检查，但缺少真实浏览器逐动作执行证据。",
        "按原型内 data-ac 生成 ARUN-*，在真实浏览器执行后用 --acceptance-run 重新校验；缺证据时不得声明原型完成。",
    ),
    "PROTO-BROWSER-EVIDENCE-INCOMPLETE": (
        "当前原型的版本、AC 与实际浏览器结果尚未完整对应。",
        "核对现有基线，补跑缺失 AC，记录 actual_result、evidence_refs 和实际环境；模拟结果不补浏览器覆盖，执行记录与最终验收签署分别判断。",
    ),
    "PROTO-UNHANDLED-ACTION": (
        "静态检查未识别该动作绑定，请核对控件与处理器。",
        "先实际操作控件核对结果。可识别唯一 ID 的直接监听和同一代码块内的 const 引用。已有监听时核对目标和作用范围，避免重复注册。",
    ),
    "PROTO-FORWARDED-PAGE-UNCHECKED": ("入口指向本地页面，目标页未纳入本次检查。", "单独检查所列目标页及依赖，再在浏览器核对跳转条件和传值。"),
    "PROTO-ORPHAN-HANDLER": (
        "注册处理器尚未与静态可识别入口或本次运行证据对应；可能动态生成，也可能确实遗漏。",
        "先从真实页面打开对应浮层，核对动态 data-action 控件及本次基线证据；确认入口缺失才恢复，确认无用或获准删除才移除处理器。控件可见不等于提交验证通过。",
    ),
    "PROTO-UNREACHABLE-VIEW": (
        "页面、弹窗或抽屉被显式隐藏，但没有静态可发现的入口或路由。",
        "先核对动态入口并实际打开；确认缺路由才修复 data-action/data-view，确认不再需要且获准时才删除。不能仅凭静态未定位就判定死页面。",
    ),
    "PROTO-REVIEW-UIACTION-NAMESPACE": (
        "评审开关等纯界面动作错误占用了业务 ACT-* 命名空间。",
        "将其改为 UIACT-REVIEW-*，并保证切换前后业务动作、状态、字段、指标和表单值不变。",
    ),
    "PROTO-METRIC-ID-SEMANTIC-COLLISION": (
        "同一个 METRIC-* 被多个业务含义复用，公式、来源和验收无法一一追溯。",
        "不同业务含义分配不同 METRIC-*；同一指标重复展示时使用相同 data-metric-label 和同一口径定义。",
    ),
    "PROTO-METRIC-LABEL-MISSING": (
        "重复指标卡没有足够的语义标签，静态门禁无法证明它们是否为同一指标。",
        "为重复 data-metric 增加稳定 data-metric-label，或为不同含义分配不同 METRIC-*。",
    ),
    "PROTO-DYNAMIC-METRIC-ID-REUSE": (
        "动态指标工厂用一个固定 METRIC-* 承载多个运行时标签，运行后会把不同口径压成一个 ID。",
        "让工厂接收并输出每个指标自己的稳定 METRIC-*，或改为按已定义指标配置渲染。",
    ),
    "PROTO-UNKNOWN-CONTRACT-INCOMPLETE": (
        "原型只显示 UNK-* 或“待确认”，却没有把未知项绑定到可关闭的责任合同。",
        "为每个 data-unk/注册表项补 priority、owner、blocks_stage、affected_refs 和 fallback；评审前按依赖批量向责任人澄清。",
    ),
    "PROTO-UNKNOWN-CONFIRMED-CONFLICT": (
        "同一原型对象同时携带已确认状态和开放 UNK-*，属于证据状态冲突。",
        "依据 DEC/source 裁决：已确认则关闭并移除当前 data-unk；仍未知则撤销 confirmed，保留 owner、阻断阶段和回退。",
    ),
    "PROTO-REVIEW-LINKAGE-MISSING": (
        "评审编号与右侧说明卡没有稳定双向关联。",
        "RC4 使用 marker 的 data-review-ref 关联卡片 data-review-point，并匹配 context/number；旧格式 data-review-id 只作迁移诊断。补浏览器双向定位证据。",
    ),
    "PROTO-REVIEW-SELECTION-NOT-SYNCED": (
        "评审编号点击后没有可验证的左右同步选中状态。",
        "RC4 处理器读取 data-review-ref/data-review-point，更新两侧 aria-current 及目标框选；旧式 data-review-id 不应用于新工作台。实际验证点击与滚动。",
    ),
    "PROTO-REVIEW-LENS-COSMETIC": (
        "共识/前端/后端/测试镜头只有按钮外观变化，没有角色所需内容差异。",
        "用 data-review-role 标记控件、data-review-lens 标记对应内容；镜头只改变密度，不得改变事实。",
    ),
    "PROTO-REVIEW-WORKSPACE-LEGACY": (
        "旧评审叠加缺少当前上下文、声明分母或产品副作用边界。",
        "保留完整产品操作；按实际 presentation_mode 对齐同基线 manifest。contextual 用就近抽屉，tabs 用三页签，不为校验改业务布局。",
    ),
    "PROTO-REVIEW-WORKSPACE-MANIFEST-INVALID": (
        "评审工作台没有唯一、可解析的同源投影索引。",
        "在同一 HTML 内嵌 application/json 的 review-workspace-manifest，并按 review-workspace schema 校验。",
    ),
    "PROTO-REVIEW-CONTEXT-CONTRACT": ("CurrentContext 声明或只读绑定不完整。", "以最上层业务浮层否则活动 VIEW 为当前上下文；只允许产品 ACT-* 改变它。"),
    "PROTO-REVIEW-DECLARED-DENOMINATOR": ("官方评审点分母重复或不唯一。", "让 review_contexts 的有序 review_point_refs 成为唯一分母；Candidate 不得自动晋级。"),
    "PROTO-REVIEW-POINT-COVERAGE": ("声明评审点与可见卡片、落点或上下文归属不闭合。", "对齐 manifest、marker 和 card；无 UI 落点时显式 marker_required=false。"),
    "PROTO-REVIEW-CONTEXT-NUMBERING": ("评审编号没有在当前上下文内按声明顺序从 1 开始。", "按每个 Context 的 review_point_refs 重编号，Overlay 关闭后恢复父上下文编号。"),
    "PROTO-REVIEW-PRODUCT-FINGERPRINT-INVARIANT": ("纯评审动作缺少产品指纹不变量机制。", "分别捕获 Product/Review Fingerprint，并用浏览器证据证明 UIACT-REVIEW-* 前后产品指纹相同。"),
    "PROTO-REVIEW-TAB-OWNERSHIP": ("tabs 模式的信息所有权缺失、错位或重复。", "总览讲全局，功能与流转讲当前上下文，边界与验收持有规则/状态/指标/AC 详情。"),
    "PROTO-REVIEW-STATUS-AXES": ("评审卡没有同步显示业务状态、验证状态和证据来源。", "从同一 ReviewPoint 投影紧凑状态行，勿把三条轴合并或制造三套工作流。"),
    "PROTO-REVIEW-SHARE-LOCATOR": ("分享定位没有绑定 baseline/context/point/tab。", "移除 Journey/Step/Role 定位，首次 hydration 后再建立产品指纹基线。"),
    "PROTO-REVIEW-PROGRESS-DENOMINATOR": ("可见进度不是声明的适用评审点分母。", "浏览不推进进度；只有 confirmed 或 accepted_with_gap 评审处置计入完成。"),
    "PROTO-REVIEW-COLD-READ": ("冷读通过没有未参与者证据。", "让产品、前端、后端、测试分别在 3 分钟内冷读并记录召回、误猜和首次澄清。"),
    "PROTO-REVIEW-LEVEL": ("评审层恢复了额外一级模式或缺少目标等级的必要入口。", "核对实际评审等级和 presentation_mode；contextual 不要求三页签，tabs 才核对其页签归属。"),
    "PROTO-REVIEW-CANDIDATE-DIFF": ("Candidate Set 与声明评审点存在未裁决差集。", "人工决定声明或不适用并留依据；门禁不得自动改变官方分母。"),
    "PROTO-REVIEW-SEMANTIC-COVERAGE": ("影响实现或验收的页面语义没有完整映射到人类评审说明。", "从 PRD、Stage 0、页面合同和稳定锚点重建语义分母；每项映射 ReviewPoint 或给出有依据的不适用。"),
    "PROTO-REVIEW-HUMAN-COPY-LEAK": ("稳定 ID、字段名或机器枚举泄露到人类主阅读区。", "主阅读面改写成自然语言；技术标识统一移入默认收起的技术追溯。"),
    "PROTO-REVIEW-TECHNICAL-TRACE": ("技术追溯缺失、默认展开或没有覆盖机器映射。", "只保留一个默认收起的 data-review-trace，并覆盖本次 manifest 的稳定 ID、字段名和枚举。"),
    "PROTO-REVIEW-ROLE-DETAIL": ("复杂评审点缺少可按需展开的前端、后端或测试实施说明。", "在自然语言摘要下补一个默认收起的三段实施详情；简单项不要机械展开。"),
    "PROTO-REVIEW-DIAGRAM-DECISION": ("复杂度与应显示的流程/状态/数据图不一致。", "按跨页、跨角色、跨系统、三步依赖和关键状态触发精确决定；简单 CRUD 明确不画图。"),
    "PROTO-REVIEW-DIAGRAM-VISIBLE": ("声明图没有在正确页签唯一可见，或出现未声明图。", "核心流程放总览；状态图和数据流图放边界与验收，并与 diagram_contract 一一对应。"),
    "PROTO-REVIEW-DIAGRAM-CONTEXT": ("核心流程图没有映射并高亮当前 CurrentContext。", "为图中页面/浮层节点绑定 data-review-flow-context，并随产品上下文唯一更新当前高亮。"),
    "PROTO-REVIEW-EXECUTABLE-EXAMPLE": ("复杂上下文缺少少量可直接执行的正反例，或样例与 AC/Context 漂移。", "在边界与验收保留 2—6 条样例，至少一正一反，写清前提、动作、可见结果、领域结果和 AC。"),
    "PROTO-REVIEW-METRIC-UNCOVERED": ("指标表面缺少逐项可计算、可验收的口径说明。", "为每个 METRIC-* 冻结对象、公式、时间窗、状态过滤、去重、来源、刷新、空值、单位和下钻，并在右栏可见。"),
    "PROTO-REVIEW-STATE-PATH-UNCOVERED": ("工作流或看板缺少允许流转、守卫和非法路径说明。", "补齐来源状态、目标状态、触发动作、角色、守卫、失败结果、事件和恢复，并映射到当前 Context。"),
    "PROTO-REVIEW-OVERLAY-UNCOVERED": ("业务弹窗、抽屉或二级页面没有独立评审上下文。", "把二级业务表面声明为 MODAL/DRAWER/POPOVER Context，绑定父页面、入口、功能点和验收。"),
    "PROTO-REVIEW-PAGE-CONTRACT-MISSING": ("评审页面没有 PAGE-CONTRACT，无法建立可信功能分母。", "为每个 VIEW 声明 primary、layout 和 surfaces，再从页面合同生成语义覆盖账本。"),
    "PROTO-REVIEW-PAGE-CONTRACT-MISMATCH": ("PAGE-CONTRACT 与评审 Context 的页面表面声明不一致。", "以批准的页面合同为权威，对齐 surfaces；不能通过删减 manifest 逃避覆盖。"),
    "PROTO-REVIEW-SEMANTIC-REF-UNRESOLVED": ("评审语义引用没有解析到同一 PRD 基线。", "把 subject、source、target 和 unknown 稳定 ID 写回同 hash PRD，禁止用原型观察伪造业务事实。"),
    "PROTO-REVIEW-CANDIDATE-DECLARATION-OVERLAP": ("同一业务事实同时存在于 Candidate 与正式 Declaration。", "已确认并绑定来源的 subject_ref 必须移出 candidate_review_points；未确认时只保留 Candidate GAP。"),
    "PROTO-REVIEW-LAYOUT-NONOVERLAP": ("评审区可能覆盖或压坏产品主操作区。", "桌面参与布局并可折叠/调宽；用浏览器证明业务浮层和反馈高于评审区。"),
    "PROTO-REVIEW-OVERLAY-DETECTION": ("业务浮层探测缺失或 topmost 解析有歧义。", "优先产品 Context Event，再用声明探测；MutationObserver 只触发重新解析。"),
    "PROTO-REVIEW-TARGET-RESOLUTION": ("评审目标没有在 CurrentContextRoot 内得到唯一可见结果。", "只在当前上下文查找，0 个 unresolved，多于 1 个 BLOCK；禁止全局取第一个。"),
    "PROTO-REVIEW-TARGET-MODE-INVALID": ("评审点 target_mode 缺失、无效或不适用于该对象。", "声明正确 target_mode；context_root 仅用于 VIEW/REG，其他对象使用 selector_exactly_one。"),
    "PROTO-REVIEW-WORKSPACE-SCHEMA": ("评审 manifest 的字段或结构不符合已声明合同。", "按 JSON 路径修复 manifest 的缺失、类型或多余字段；参考 schemas/review-workspace.schema.json 和包内示例。"),
    "PROTO-REVIEW-SUBJECT-UNRESOLVED": ("ReviewPoint.subject_ref 不在本次权威 PRD 基线中。", "把该业务事实定义并追溯到当前 PRD，或降为 PROTO-OBS-* Candidate GAP，禁止伪造稳定 ID。"),
    "PROTO-REVIEW-SOURCE-UNRESOLVED": ("ReviewPoint.source_refs 引用了本次权威 PRD 基线中不存在的来源或决定。", "补齐真实 SRC/DEC/REQ 定义与来源登记，或撤销已确认声明。"),
    "PROTO-REVIEW-AC-UNRESOLVED": ("ReviewPoint.acceptance_refs 引用了本次权威 PRD 基线中不存在的验收标准。", "在当前 PRD 机器可读验收中定义该 AC，或移除错误引用。"),
    "PROTO-REVIEW-REF-UNRESOLVED": ("ReviewPoint 的角色、前置、结果、边界或目标引用不在本次权威 PRD 基线中。", "在当前 PRD 中定义并追溯该稳定 ID，或把未知语义登记为有责任人的 UNK-*。"),
    "PROTO-REVIEW-RECORD-PERSISTENCE": ("评审记录不能稳定持久化或跨基线隔离。", "使用 baseline+context+point 键；单 HTML 支持 localStorage 与 JSON 导入导出。"),
    "PROTO-REVIEW-LANGUAGE-MISMATCH": (
        "评审 manifest 与 HTML 声明了不同的人类语言。",
        "让 manifest.language 与 html[lang] 跟随用户语言；稳定 ID 和机器枚举保持原值，不用关键词禁令代替人工语言复核。",
    ),
    "PROTO-REVIEW-ROLE-PACKET-INCOMPLETE": (
        "角色镜头只是内容过滤或摘要，没有覆盖该角色启动工作所需的完整槽位。",
        "按 product/frontend/backend/qa 的 data-review-slot 合同补齐工作包；未知语义绑定 UNK-*，不要编造技术决定。",
    ),
    "PROTO-REVIEW-ROLE-APPLICABILITY-MISMATCH": (
        "角色是否受影响的机器索引与人类可见工作包不一致。",
        "受影响角色使用 active 并补齐槽位；确实不受影响时使用 not_affected、清空合同槽位并显示具体原因。",
    ),
    "PROTO-REVIEW-CONFIRMED-NO-EVIDENCE": (
        "评审步骤被标为已确认，却没有 SRC-* 或 DEC-* 作为确认依据。",
        "补充可核对来源/决定；只有原型现状、模型建议或演示行为时降为 proposed/unknown 并绑定 UNK-*。",
    ),
    "PROTO-REVIEW-VERIFICATION-NO-EVIDENCE": (
        "评审步骤把实现写成已检查、验收或失败，却没有 EVD-* / ARUN-* 运行证据。",
        "保持 verification_status=not_run，或绑定真实运行证据后再按实际证据等级升级；不得用作者自述替代。",
    ),
    "PROTO-REVIEW-STATUS-AXIS-HIDDEN": (
        "业务确认状态或验证证据状态只藏在机器清单里，人类接收者看不到。",
        "在每个 STEP 工作包中分别显示 business 与 verification 状态轴、原值和本地语言含义。",
    ),
    "PROTO-REVIEW-STATUS-AXIS-DRIFT": (
        "人类可见状态与 review manifest 的状态值不一致。",
        "从同一 STEP 记录投影两条状态轴，禁止在 HTML 中手写另一套状态。",
    ),
    "PROTO-REVIEW-STATUS-AXIS-DUPLICATE": (
        "同一 STEP 状态轴在人类界面重复出现，可能同时展示相互冲突的结论。",
        "每个 STEP/axis 只投影一次；由 manifest 的同一记录生成标签并删除陈旧副本。",
    ),
    "PROTO-REVIEW-VERIFICATION-ARUN-UNRESOLVED": (
        "评审步骤声称浏览器、集成、验收或失败证据，但引用的 ARUN 未在本次门禁中提供。",
        "保持 not_run，或把对应 ARUN 文件随门禁一起提供；伪造 EVD/ARUN 标识不能升级证据等级。",
    ),
    "PROTO-REVIEW-VERIFICATION-LEVEL-UNPROVED": (
        "已提供的 ARUN 环境或结论不足以支持评审步骤声明的验证等级。",
        "按真实 ARUN 环境、失败记录和有证据签署结论降级或补测，不得越级宣传。",
    ),
    "PROTO-REVIEW-VERIFICATION-BASELINE-DRIFT": (
        "评审步骤引用了其他基线版本的验收记录，旧证据不能证明当前语义。",
        "提供 baseline_version 与当前 review baseline 完全一致的 ARUN，或把验证状态降回真实等级。",
    ),
    "PROTO-REVIEW-VERIFICATION-AC-UNPROVED": (
        "ARUN 存在但没有覆盖当前 STEP 对应的 TEST→AC，属于无关证据借用。",
        "让该 STEP 的 QA 场景绑定 TEST/AC，并随门禁提供覆盖对应 AC 的 ARUN；accepted 必须通过全部相关 AC。",
    ),
    "PROTO-REVIEW-MODEL-COVERAGE-AMBIGUOUS": (
        "旅程没有说明状态机或数据流是遗漏还是确实不适用。",
        "分别登记 FLOW/STM/INT|EVT|ENT 引用；确实无状态或数据流时在 not_applicable 显式声明。",
    ),
    "PROTO-REVIEW-MODEL-NOT-VISIBLE": (
        "旅程引用了流程、状态机或数据流，但人类工作台没有对应可见模型。",
        "分别投影 data-review-model 与 data-review-model-ref；不要用一张万能流程图或隐藏 JSON 冒充人类走读。",
    ),
    "PROTO-REVIEW-MODEL-NA-HIDDEN": (
        "状态机或数据流被声明为不适用，但人类看不到原因。",
        "使用 data-review-model-na 显示具体不适用理由；无法判断时改为 active 并登记 UNK-*。",
    ),
    "PROTO-REVIEW-SCENARIO-NOT-VISIBLE": (
        "验收场景只存在于 manifest，测试无法从工作台定位 TEST→AC。",
        "为每个场景显示 data-review-scenario=TEST-* 与 data-review-acceptance-ref=AC-*，并呈现覆盖 STEP 和证据要求。",
    ),
    "PROTO-REVIEW-CONTRACT-REF-HIDDEN": (
        "角色工作包没有显示其规则、状态或 AC 引用，摘要会退化成第二份孤立说明。",
        "把 manifest.contract_refs 作为可见引用或可展开来源清单呈现；业务正文继续以 PRD/Truth 为权威。",
    ),
    "PROTO-REVIEW-RISK-NOT-TESTED": (
        "步骤声明了边界、权限、恢复或网络并发风险，但验收场景未覆盖。",
        "从同一 TEST/AC 补充该风险维度、双结果与证据要求，不要在 HTML 另写一套测试。",
    ),
    "PROTO-REVIEW-MODE-MISSING": (
        "评审信息被塞进单一长列表或抽屉，不能按接收者当前任务渐进展开。",
        "按适用范围提供 orientation/journey/focus/page/acceptance，并让复杂主链从旅程进入、单次只聚焦一个 STEP-*。",
    ),
    "PROTO-REVIEW-COMPACT-OVERLAY": (
        "窄屏评审面板会遮住产品上下文，无法同时完成页面核对。",
        "使用 fullscreen-switcher 在产品与评审之间切换，保留当前 STEP 与返回目标，再用浏览器证据验证。",
    ),
    "PROTO-REVIEW-DESKTOP-SURFACE-DRIFT": (
        "桌面评审根与 manifest 的自适应表面策略不一致。",
        "在根容器同步 data-review-desktop-surface=adaptive_by_mode_and_page；不要把固定右栏写成全局默认。",
    ),
    "PROTO-REVIEW-PAGE-PRESENTATION-MISSING": (
        "进入聚焦评审的页面没有声明与页面任务匹配的呈现方式。",
        "为该 VIEW-* 登记 page_profile、focus_surface、collision_policy 和理由，并投影到同名 data-review-* 属性。",
    ),
    "PROTO-REVIEW-PAGE-PRESENTATION-DUPLICATE": (
        "同一页面存在多个相互竞争的评审呈现定义。",
        "每个 VIEW-* 只保留一条当前有效映射；屏幕变化由该映射的响应式实现处理。",
    ),
    "PROTO-REVIEW-PAGE-PRESENTATION-DRIFT": (
        "可见页面评审表面与 manifest 不一致，接收者无法判断哪个布局有效。",
        "同步 data-review-page-profile、data-review-focus-surface 与 data-review-collision-policy，并用浏览器验证遮挡和宽度。",
    ),
    "PROTO-REVIEW-PAGE-PRESENTATION-ORPHAN": (
        "页面评审表面引用了不存在或未登记的 VIEW-*。",
        "绑定真实 page-VIEW-* 根并从 manifest 删除孤立映射；不得用截图坐标代替页面身份。",
    ),
    "PROTO-REVIEW-BASELINE-DRIFT": (
        "评审工作台与本次 PRD 不是同一内容基线，角色说明可能已经过期。",
        "从权威 PRD 重新生成投影索引并写入其 SHA-256；同一 CHG 内同步人类投影与 machine handoff。",
    ),
    "PRD-FACET-REQUIRES-L2": (
        "轻量需求卡启用了数据上报、系统集成、批量导入导出或高风险治理规格，L1 无法承载完整跨角色合同。",
        "升级到 L2 统一 PRD，并补齐适用的来源、映射、状态、异常、审计与验收；不要用关键词把高风险切片伪装成 L1。",
    ),
    "PROTO-DYNAMIC-CLASS-POLLUTION": (
        "业务描述被动态拼进 CSS class，可能造成样式失效、选择器污染或未转义内容进入 DOM。",
        "class 只保留固定语义 token；把说明写入转义后的 textContent/单元格，并核对表头与数据列顺序。",
    ),
    "PROTO-JS-SYNTAX": (
        "静态检查发现 JavaScript 语法错误。",
        "修复对应脚本块并检查文档尾部完整性。",
    ),
}

PREFIX_GUIDANCE: tuple[tuple[str, str, str], ...] = (
    ("SPEC-", "当前声明、范围归属或证据记录有待核实。", "按技术明细修复对应声明；缺少实际决定/证据时保留缺口，不为通过门禁编造来源。"),
    ("CUSTOM-", "项目本地扩展规则无效或未满足。", "检查 custom/validators 下的声明式 YAML；只允许正则规则，不执行本地 Python。"),
    ("CUST-", "项目本地需求规范未满足。", "按本地规则的 message 与 ref 修复工件，必要时由团队规范负责人调整规则。"),
    ("AUTH-", "需求来源或写入面存在未裁决冲突。", "由解释责任人创建 DEC-CONFLICT-*，限定适用范围并重新投影受影响工件。"),
    ("HANDOFF-", "交接包与需求基线或其他投影不一致。", "对齐基线 hash、责任人、稳定 ID 和验收引用，不要在交接包中另造规则。"),
    ("AI-", "AI 产品能力缺少适用的运行时治理合同。", "补充输入输出、版本、权限、人工门、回退、评测和观测引用。"),
    ("ACCEPTANCE-", "验收执行记录无效或与其结论矛盾。", "按 acceptance-run schema 修复执行环境、实际结果、证据、缺陷和签署结论。"),
    ("PROTO-REVIEW-STEP-ANCHOR", "评审 STEP 与其人类工作包 DOM 锚点不唯一或未闭合。", "让每个 manifest STEP 恰好绑定一个同 ID 的 data-review-step 与 manifest.dom_anchor；移除幽灵或重复工作包。"),
    ("PROTO-REVIEW-LENS-", "角色镜头只有外观或内容标签，没有形成真实可达的角色投影。", "读取 data-review-role 并更新根容器 data-review-active-role；保留关联角色入口并用浏览器证据验证。"),
    ("PROTO-STATIC-CONFLICT", "静态声明与页面结构不符。", "核对交付对象；交互页移除 --static-report，空白报告请提供正文。"),
    ("PROTO-CSS-", "CSS 污染可能隐藏或破坏交互状态。", "移除全局 !important 污染，并将可见性规则限制在所属组件和 data-state。"),
    ("PROTO-", "原型缺少可测试交互或状态合同。", "使用稳定 data-testid/data-action/data-state/data-field 和可见结果修复对应元素。"),
    ("PRD-", "PRD 缺少当前交付阶段所需的需求合同。", "按引用位置补齐经确认的规则、稳定 ID、异常和验收，不得发明值。"),
    ("REQ-", "需求生命周期记录不完整或不一致。", "修复对应字段并保留稳定 ID、来源、决策和审计历史。"),
)

EN_FINDING_GUIDANCE: dict[str, tuple[str, str]] = {
    "PRD-FRONTMATTER": ("The PRD YAML metadata is malformed; its content check could not complete.", "Repair brackets, quoting, indentation or the closing delimiter at the reported location; do not rewrite business rules."),
    "PRD-PENDING-EXECUTION": (
        "The same passage leaves a choice pending yet requires execution with defaults before confirmation.",
        "Check the passage and its authority at ref. Cite an authorized interim decision and clarify what remains open, or remove the unsupported execution promise. Keep counterexamples and concept-only assumptions distinct from implementation policy.",
    ),
    "PROTO-INLINE-NATIVE-COLLISION": (
        "The inline handler named in ref may resolve to a native control or document member rather than the application function.",
        "Click the control located by ref's line, column, event and handler. If it fails, bind the application function through an explicit namespace or event listener, then verify the expected result. This bounded check covers located DOM and direct HTML-write literals, not all dynamic interactions.",
    ),
    "PROTO-NO-DOMAIN-STATE": (
        "An explicitly declared write/transition lacks a recognized static mutation mechanism; not every prototype requires persistence.",
        "Inspect ref and its sources. Read-only filtering/details need no write feature or technical field. External/dynamic effects remain unverified; this check does not consume write-runtime evidence and review-panel visibility cannot prove a business write.",
    ),
    "PROTO-TRANSIENT-ONLY": (
        "Only transient feedback was recognized; fulfillment of the specified outcome remains unproven.",
        "Check the action's visible result. Explain when feedback alone is intended; inspect actual effects and subsequent reads when writes are required. A success toast is not write evidence, and read-only features need no added persistence.",
    ),
    "PROTO-CSS-UNREADABLE-TYPE-SCALE": (
        f"The declared font size is below the {MIN_FONT_PX:g}px prototype check threshold. Verify the rendered size in the browser.",
        "Locate the text at ref and inspect the winning style and computed font size at the target viewport. If too small, use the project's body text size and recheck.",
    ),
    "PROTO-CSS-IMPORTANT-POLLUTION": (
        "An !important declaration overrides the cascade; its presence alone does not prove a functional or usability defect.",
        "Review matched elements, scope and default/error/focus/hidden states at ref. Keep justified overrides, fix evidenced interference, and record browser results.",
    ),
    "SPEC-OPEN-DECISION": ("A business choice is still open; its dependent behavior cannot be implemented by guessing.", "Check this UNK's scope and blocking stage, then obtain the needed source or authorized decision. Unaffected work can continue."),
    "SPEC-CONTENT": ("The text may still allow different business interpretations.", "Read the cited sentence and its rule references first. Resolve a real gap or record why the candidate does not apply; do not merely add a review pass."),
    "SPEC-SEMANTIC-NOT-PROVEN": ("The records do not yet establish that this scope was reviewed.", "Review its sources and distinguishing counterexamples, then record the actual result. Do not fabricate a pass."),
    "SPEC-REVIEW-LOCATION": ("The tool could not locate this content; that does not prove it is missing.", "Locate the existing goal, behavior or acceptance text. An ADS marker can help without adding a duplicate section."),
    "SPEC-EMPTY-SECTION": ("No content was located inside the matched headings, columns or acceptance labels.", "Check the original, child sections and extraction hierarchy first. Fill genuinely empty content in place; repair the locator if content exists. Do not duplicate sections or invent rules."),
    "ACCEPTANCE-NO-EXECUTION": ("Acceptance has no executed items to support it.", "Keep pending until actual execution is recorded; making items optional does not execute them."),
    "ACCEPTANCE-RESULT-MISSING": ("A failed or blocked item has no observed outcome.", "Record the actual failure or blocking reason; do not mark an unexecuted item as passed."),
    "ACCEPTANCE-DUPLICATE-RUN": ("Different files claim the same run identity.", "Resolve the authoritative record for this execution; separate executions need separate IDs and updated references."),
    "ACCEPTANCE-BASELINE-MAPPING": ("The AC and requirement do not match the declared mapping.", "Compare this item's executed scope with the specification. Keep the original record and retest if the scope changed."),
    "ACCEPTANCE-BASELINE-REQ": ("The referenced requirement is undefined in this specification.", "Check the requirement ID and baseline. An exclusion or reference does not define a requirement."),
    "ACCEPTANCE-BASELINE-AC": ("The referenced acceptance criterion is undefined in this specification.", "Check the AC and baseline against the executed scenario."),
    "ACCEPTANCE-BASELINE-HASH": ("The baseline hash is missing or differs from the supplied specification.", "Recover the original baseline and verify applicability. Preserve the historical digest."),
    "PROTO-BROWSER-EVIDENCE-INCOMPLETE": ("Current prototype version, ACs and browser results are not fully matched.", "Check the existing baseline and execute missing ACs in a browser. Record actual outcomes, references and environment; simulation does not fill browser coverage, and execution is separate from sign-off."),
    "GATE-MISSING-INPUT": ("The selected gate is missing a required input.", "Provide the input named by the finding and rerun the same command."),
    "GATE-NOT-FILE": ("An input path is not a readable file.", "Correct the path, confirm the file exists, and rerun the same command."),
    "GATE-INPUT-FORMAT": ("This tool reads text artifacts; the binary or Office input was not checked.", "Preserve the original and export a corresponding UTF-8 text projection: Markdown for PRD, HTML for prototype, YAML/JSON for structured inputs. Rerun with that projection; render and inspect the Word original separately for images, tables and layout."),
    "GATE-INPUT-ENCODING": ("The input is not readable as UTF-8 text; its business content was not checked.", "Confirm the format and encoding, preserve the original, and save a UTF-8 text copy before rerunning. Do not merely rename the file or ignore decoding errors."),
    "GATE-INPUT-READ": ("The input could not be read; its business content was not checked.", "Check the named path, file type and read permission, restore access, then rerun the command."),
    "REQ-FORMAT": ("The requirement profile reads YAML registers; this input is Markdown.", "Keep the Markdown content and rerun with --profile prd --prd <file>."),
    "REQ-PARSE": ("The requirement register is not readable UTF-8 YAML.", "Repair YAML syntax or use the PRD profile for a Markdown artifact."),
    "REQ-SCHEMA": ("The requirement register violates its JSON Schema.", "Use finding.ref to repair the field against the requirement-register template."),
    "INTAKE-SCHEMA": ("The requirement intake card violates its contract.", "Use finding.ref and the requirement-intake template to repair the missing or invalid field."),
    "PRD-DANGLING-REF": ("A stable ID is referenced but has no definition site in the PRD.", "Define the ID at an authoritative location or correct the reference."),
    "PRD-ID-PREFIX-COLLISION": ("A truncated ID rule maps multiple enum values to the same ID.", "Use the full code or another collision-free stable-ID rule."),
    "PRD-STATE-COUNT-MISMATCH": ("A stated state count differs from the referenced state machine.", "Align the claim and the state-machine rows."),
    "PRD-GUARD-CONTRADICTION": ("An action's allow set conflicts with its guard reject set.", "Align the allowed, rejected and illegal transition sets."),
    "PRD-ENUM-NOT-DEFINED": ("A cardinality or enum contract is incomplete or inconsistent.", "Align counts and define every business enum in a rule or state machine."),
    "PRD-DUPLICATE-STABLE-ID-DEFINITION": ("A stable ID is defined more than once across authoritative PRD tables.", "Keep one definition; turn other occurrences into references or assign a new stable ID."),
    "PRD-NO-FRONTMATTER": ("The input is not Markdown with YAML front matter.", "Keep the delivery format; supply verified text/declarations only for this structural check, and inspect document layout separately."),
    "PRD-UNKNOWN-METADATA-DRIFT": ("The same unknown has conflicting fields at two located declarations.", "Inspect the sources, row numbers and field in the message; repair the actual conflict without adding duplicate declarations."),
    "SPEC-UNKNOWN-STATUS-UNLOCATED": ("The parser cannot locate the status of an existing unknown.", "Review the named row and column meaning; keep the gap instead of assuming the status is absent or closed."),
    "PROTO-DYNAMIC-DECLARATIONS": ("JS declarations were found without resolved template or DOM bindings.", "Verify the candidate IDs, rendered behavior and metric definitions; retain unresolved candidates until the relevant evidence exists."),
    "PRD-DUPLICATE-UNKNOWN-DEFINITION": ("One UNK-* has multiple authoritative definitions.", "Keep one structured record and make every other projection reference that ID."),
    "PRD-CONFIRMED-DECISION-CONFLICT": ("Incompatible confirmed decisions share a scope.", "Check the original decision, scope and effective date before applying either."),
    "PRD-DECISION-SOURCE-UNVERIFIED": ("The cited decision or clause could not be verified.", "Check the original source and its application to this decision."),
    "PRD-CONFIRMED-DECISION-NO-AUTHORITY": ("A confirmed DEC-* has no accountable human or authoritative source.", "Bind a named decision or SRC/EVD evidence; keep model inference, competitor patterns, and prototype observations pending."),
    "PRD-AC-NOT-FALSIFIABLE": ("An AC-* lacks executable dual results, a counterexample, or evidence.", "Specify precondition, action/input, visible result, domain result, negative/boundary path, and evidence."),
    "PRD-REPRESENTATION-GAP": ("An error or trace value has no declared carrier and may be mistaken for persistent business data.", "Classify it as persistent business data, transient response, audit/log data, or a derived projection; register an unknown when undecided."),
    "HANDOFF-PROTOTYPE-ACTION-NOT-IN-PRD": ("The prototype exposes a product action absent from the PRD baseline.", "Define the ACT-* actor, precondition, result, recovery and acceptance in the PRD, or use UIACT-* for review-shell behavior."),
    "HANDOFF-PROTOTYPE-FIELD-NOT-IN-PRD": ("The prototype field has no PRD field contract.", "Define its source, type, requiredness, authorization, validation and sensitivity in the PRD, or remove it."),
    "HANDOFF-PROTOTYPE-METRIC-NOT-IN-PRD": ("The prototype metric has no PRD caliber contract.", "Define meaning, numerator, denominator, scope, time window, deduplication, refresh, empty-value behavior and authority."),
    "HANDOFF-EMPTY-READY": ("Ready handoff has no actual work scope.", "Reference the existing module and acceptance in a packet, or keep draft; do not invent empty IDs."),
    "HANDOFF-READY-PLACEHOLDER": ("Ready handoff still contains placeholders.", "Supply the real scope, receiving owner or reference at the location; keep unresolved work in draft."),
    "HANDOFF-STEP-NOT-IN-PRD": ("A packet references a STEP-* that is absent from the PRD baseline.", "Remove the ghost reference or baseline the complete STEP-* card before handoff."),
    "HANDOFF-PACKET-STEP-MISSING": ("The manifest declares a STEP-* that is absent from the packet body.", "Reference the STEP-* in the packet and preserve its implementation semantics."),
    "HANDOFF-STEP-INCOMPLETE": ("A PRD implementation step lacks a required implementation facet.", "Complete the facet named in the finding; explicitly state none when it is genuinely not applicable."),
    "HANDOFF-STEP-CONTRACT-MISSING": ("A ready-for-implementation packet has no implementation_step_refs.", "List every implemented STEP-* or return the packet to review_ready."),
    "HANDOFF-PRD-STEP-NOT-PACKETED": ("A PRD STEP-* is not covered by any ready implementation packet.", "Assign it to an owned packet or remove it from scope through an approved baseline change."),
    "PRD-STRUCTURE": ("The document does not contain a verifiable unified-PRD structure.", "Add real business content using the unified PRD template; do not copy empty headings."),
    "STAGE0-PLACEHOLDER": ("The Stage 0 artifact is still an unfilled template and proves no inventory facts.", "Replace placeholders and zero hashes with sourced observations, or register owned UNK-* items."),
    "STAGE0-REACHABILITY-NOT-DECLARED": ("Stage 0 found a core action or handler but has no structured critical-chain reachability inventory.", "Keep the legacy inventory compatible, then add only the in-scope critical chains with sourced processing, outputs, next entry/guard and recovery paths."),
    "STAGE0-CHAIN-CONTRACT-INVALID": ("The critical-chain contract is incomplete and cannot prove reachability.", "Complete the sourced action, processing, four output facets, next entry/guard, reachability and break references without inventing target rules."),
    "STAGE0-CHAIN-REACHABILITY-CONTRADICTION": ("A chain claims reachable or terminal while required processing, outputs or successor evidence is missing.", "Correct the observed verdict; use unknown/broken plus an owned break record when the source cannot prove reachability."),
    "STAGE0-CHAIN-REF-TYPE-MISMATCH": ("A critical-chain reference resolves to the wrong inventory object type.", "Point action_ref to an action, processing_refs to handlers/processes, and each output facet to the matching object, state, version or identity item."),
    "STAGE0-CHAIN-UNRESOLVED-UNTRACKED": ("A critical-chain gap is not linked to the reachability-break register.", "Create an INV-BREAK-* record and link it from the link/recovery and chain; bind an owned P0 UNK-* when it is unknown."),
    "STAGE0-EMPTY-BREAK-REGISTER": ("A declared critical chain still has unassessed, missing, unknown or broken facets but its break register is empty.", "Record sourced breaks; an empty register is valid only when every declared link and recovery path is explicitly assessed."),
    "STAGE0-RECOVERY-CONTRACT-INCOMPLETE": ("Failure, return, retry and compensation are not separately inventoried.", "Mark each path observed, broken, unknown or not_applicable from source evidence; explain not_applicable and register unknowns."),
    "STAGE0-CRITICAL-BREAK-NOT-OWNED": ("An unknown critical-chain break has no owner or blocking boundary.", "Bind UNK-*, P0, owner and blocks_stage; inventory the unknown without deciding the target rule."),
    "PRD-TOO-THIN": ("The artifact lacks details required by its delivery level.", "Complete the applicable business, interaction, exception and acceptance contracts without inventing values."),
    "PRD-LANGUAGE-DRIFT": ("The document structure does not match its declared language.", "Align headings, body text, tables, questions, diagrams and tests with document_language; keep IDs and machine names unchanged."),
    "PRD-MODULE-SLICE-INCOMPLETE": ("A module slice is not locally complete for implementation and testing.", "Complete goals, flows, UI/data, rules, states, metrics, recovery, acceptance and unknowns in the same module section."),
    "PRD-FACET-REQUIRES-L2": ("A lightweight card activates data submission, integration, batch I/O or high-risk governance that L1 cannot carry safely.", "Upgrade to an L2 unified PRD and complete the applicable source, mapping, state, failure, audit and acceptance contracts; keyword padding must not bypass the upgrade."),
    "PROTO-NO-PAGE-ANCHOR": ("The prototype has no stable page anchor.", "Add a unique data-testid=\"page-VIEW-*\" to every page root."),
    "PROTO-NO-REGION-ANCHOR": ("A complex prototype has no stable region anchors.", "Add unique data-testid=\"region-REG-*\" anchors to its key business regions."),
    "PROTO-IFRAME-UNSAFE-SCHEME": ("The iframe uses an executable or unauditable URL scheme.", "Remove it; external integrations must use HTTPS and an explicit INT-* contract."),
    "PROTO-INSECURE-REMOTE-IFRAME": ("The remote iframe uses plaintext HTTP.", "Use HTTPS or replace the embed with an explicit external navigation/fallback path."),
    "PROTO-REMOTE-IFRAME-UNDECLARED": ("The remote iframe lacks ownership, fallback or browser-security attributes.", "Add data-integration-ref, data-fallback, title, sandbox and referrerpolicy."),
    "PROTO-REMOTE-IFRAME-UNVERIFIED": ("The remote iframe is declared but its runtime content and availability remain unverified.", "Execute a browser ARUN-* in the target network and role session, including fallback evidence."),
    "RESULT-INPUT": ("Invalid comparison pair.", "Provide two distinct UTF-8 CSV files or two JSON objects/arrays."),
    "RESULT-MISMATCH": ("Output differs.", "Verify the first difference against the original decision and rerun the same input."),
    "PROTO-UNHANDLED-ACTION": ("No static binding was recognized for this action.", "Try the control in the browser. Unique ID lookups can be direct or held in a same-block const. Check the target and scope before adding another listener."),
    "PROTO-FORWARDED-PAGE-UNCHECKED": ("The entry forwards to an unchecked local page.", "Check the target with its dependencies and verify routing and parameters in a browser."),
    "PROTO-ORPHAN-HANDLER": ("A registered handler is not yet matched to a static control or current runtime evidence; it may be dynamic or missing.", "Open its real page or overlay and verify the dynamic data-action control against this baseline. Restore only a confirmed missing entry; remove only confirmed unused or approved retired handlers. Visibility is not submission acceptance."),
    "PROTO-UNREACHABLE-VIEW": ("A hidden page, modal or drawer has no statically discoverable route.", "Check dynamic entry points and actually open it first. Repair a confirmed missing route; remove only a confirmed unneeded and approved surface. Static absence alone does not prove it is dead."),
    "PROTO-REVIEW-UIACTION-NAMESPACE": ("A review-only UI action uses the business ACT-* namespace.", "Rename it to UIACT-REVIEW-* without changing business state or data."),
    "PROTO-METRIC-ID-SEMANTIC-COLLISION": ("One METRIC-* ID is reused for multiple business meanings.", "Assign unique IDs to distinct metrics; repeated displays of one metric must share one semantic label and caliber."),
    "PROTO-METRIC-LABEL-MISSING": ("A repeated metric ID has no stable semantic label.", "Add data-metric-label or split distinct meanings into separate METRIC-* IDs."),
    "PROTO-DYNAMIC-METRIC-ID-REUSE": ("A dynamic metric factory reuses one fixed METRIC-* for multiple runtime labels.", "Pass a stable metric ID per defined metric or render from a metric-definition map."),
    "PROTO-UNKNOWN-CONTRACT-INCOMPLETE": ("A prototype labels an UNK-* without an owned and closable lifecycle contract.", "Add priority, owner, blocks_stage, affected_refs and fallback to every data-unk or registry entry; clarify material unknowns before review."),
    "PROTO-UNKNOWN-CONFIRMED-CONFLICT": ("One prototype object is simultaneously marked confirmed and bound to an open UNK-*.", "Resolve it from a DEC/source: remove the current unknown contract when confirmed, or remove confirmed while keeping the owned gap contract."),
    "PROTO-REVIEW-LINKAGE-MISSING": ("Review markers and note cards have no stable bidirectional link.", "For RC4, link marker data-review-ref to card data-review-point with matching context/number; data-review-id is legacy migration syntax. Verify both directions in a browser."),
    "PROTO-REVIEW-SELECTION-NOT-SYNCED": ("Review marker clicks do not expose a synchronized selection state.", "Read RC4 data-review-ref/data-review-point, update aria-current on both sides and the target outline, and verify click/scroll behavior. Do not add legacy data-review-id to a new workspace."),
    "PROTO-REVIEW-LENS-COSMETIC": ("Role lenses change controls but have no role-specific content projection.", "Bind data-review-role controls to matching data-review-lens content without changing shared facts."),
    "PROTO-REVIEW-WORKSPACE-LEGACY": ("The legacy review overlay lacks a current-context, declared-denominator or product-effect contract.", "Preserve the operable product and migrate to a context-driven Overview / Function & Flow / Boundary & Acceptance projection with a baseline-bound manifest."),
    "PROTO-REVIEW-WORKSPACE-MANIFEST-INVALID": ("The review workspace has no unique parseable projection manifest.", "Embed one application/json review-workspace-manifest and validate it against the review-workspace schema."),
    "PROTO-REVIEW-CONTEXT-CONTRACT": ("The CurrentContext declaration or read-only binding is incomplete.", "Resolve the topmost business overlay or active VIEW and let only real product ACT-* actions change it."),
    "PROTO-REVIEW-DECLARED-DENOMINATOR": ("The official review-point denominator is duplicated or ambiguous.", "Use each context's ordered review_point_refs as the sole denominator; never auto-promote candidates."),
    "PROTO-REVIEW-POINT-COVERAGE": ("Declared review points do not close across context ownership, cards, and markers.", "Align manifest, marker, and card; declare marker_required=false for facts with no UI target."),
    "PROTO-REVIEW-CONTEXT-NUMBERING": ("Review numbering does not restart from one in declaration order for the current context.", "Number each context independently and restore the parent context numbering after an overlay closes."),
    "PROTO-REVIEW-PRODUCT-FINGERPRINT-INVARIANT": ("Pure review actions have no product-fingerprint invariant mechanism.", "Capture separate Product and Review Fingerprints and prove UIACT-REVIEW-* preserves the product fingerprint in a browser."),
    "PROTO-REVIEW-TAB-OWNERSHIP": ("The three tabs have missing, misplaced, or duplicate information ownership.", "Keep global facts in Overview, current-context facts in Function & Flow, and detailed rules/state/metrics/acceptance in Boundary & Acceptance."),
    "PROTO-REVIEW-STATUS-AXES": ("A review card does not expose business status, verification status, and evidence origin together.", "Project one compact status line from the same ReviewPoint without inventing three workflows."),
    "PROTO-REVIEW-SHARE-LOCATOR": ("The share locator is not bound to baseline, context, point, and tab.", "Remove Journey/Step/Role locators and establish the initial product fingerprint only after hydration."),
    "PROTO-REVIEW-PROGRESS-DENOMINATOR": ("Visible progress does not use applicable declared review points as its denominator.", "Navigation must not advance progress; only confirmed or accepted_with_gap review dispositions resolve points."),
    "PROTO-REVIEW-COLD-READ": ("A cold-read pass has no independent participant evidence.", "Have product, frontend, backend, and QA cold-read within three minutes and record recall, guesses, and first clarification."),
    "PROTO-REVIEW-LEVEL": ("The review layer restores forbidden top-level modes or omits required controls for its level.", "R1/R2 expose only Overview, Function & Flow, and Boundary & Acceptance; R0 must not add Journey/Step/Page/Role modes."),
    "PROTO-REVIEW-CANDIDATE-DIFF": ("The candidate set has an unresolved difference from declared review points.", "Have a human declare or reject each candidate with a reason; never mutate the official denominator automatically."),
    "PROTO-REVIEW-SEMANTIC-COVERAGE": ("Implementation- or acceptance-relevant page semantics are not fully mapped to the human review projection.", "Rebuild the semantic denominator from the PRD, Stage 0, page contracts, and stable anchors; map each item to a ReviewPoint or a justified not-applicable decision."),
    "PROTO-REVIEW-HUMAN-COPY-LEAK": ("Stable IDs, field names, or machine enums leaked into the primary human reading surface.", "Rewrite the primary copy in natural language and move technical identifiers into the collapsed trace."),
    "PROTO-REVIEW-TECHNICAL-TRACE": ("The technical trace is missing, expanded by default, or incomplete.", "Keep exactly one collapsed data-review-trace and include every declared stable ID, field name, and enum mapping."),
    "PROTO-REVIEW-ROLE-DETAIL": ("A complex review point lacks on-demand frontend, backend, or QA implementation detail.", "Add one collapsed three-role detail below the natural-language summary; do not expand simple items mechanically."),
    "PROTO-REVIEW-DIAGRAM-DECISION": ("The diagram set does not match the declared complexity drivers.", "Derive only the required core-flow, state, and data-flow diagrams; declare simple CRUD as diagram-free."),
    "PROTO-REVIEW-DIAGRAM-VISIBLE": ("A declared diagram is missing, duplicated, or rendered in the wrong tab.", "Put core flow in Overview and state/data flow in Boundary & Acceptance, one DOM surface per manifest diagram."),
    "PROTO-REVIEW-DIAGRAM-CONTEXT": ("The core-flow diagram does not map and highlight the current context.", "Bind flow nodes to data-review-flow-context and keep exactly one current node synchronized with product context."),
    "PROTO-REVIEW-EXECUTABLE-EXAMPLE": ("A complex context lacks a small executable positive/negative example set or its examples drift from AC/context.", "Keep 2-6 examples with at least one positive and one negative, including precondition, action, visible/domain result, and AC."),
    "PROTO-REVIEW-METRIC-UNCOVERED": ("A metric surface lacks an itemized, computable, and testable metric contract.", "Freeze object, formula, time window, state filter, deduplication, source, refresh, null behavior, unit, and drill-down for every METRIC-* and show it in the review panel."),
    "PROTO-REVIEW-STATE-PATH-UNCOVERED": ("A workflow or board lacks allowed transitions, guards, and illegal-path behavior.", "Define source and target states, trigger, role, guard, failure result, event, and recovery, then map them to the current context."),
    "PROTO-REVIEW-OVERLAY-UNCOVERED": ("A business modal, drawer, or secondary surface has no independent review context.", "Declare it as a MODAL/DRAWER/POPOVER context and bind its parent, entry, functions, and acceptance."),
    "PROTO-REVIEW-PAGE-CONTRACT-MISSING": ("A reviewed page has no PAGE-CONTRACT, so its function denominator is not trustworthy.", "Declare primary, layout, and surfaces for every VIEW before deriving the semantic coverage ledger."),
    "PROTO-REVIEW-PAGE-CONTRACT-MISMATCH": ("The PAGE-CONTRACT and review context disagree about the page surfaces.", "Treat the approved page contract as authority and align surfaces instead of shrinking the manifest to evade coverage."),
    "PROTO-REVIEW-SEMANTIC-REF-UNRESOLVED": ("A review semantic reference does not resolve to the same PRD baseline.", "Project subject, source, target, and unknown IDs into the same-hash PRD; do not fabricate business truth from prototype observations."),
    "PROTO-REVIEW-CANDIDATE-DECLARATION-OVERLAP": ("The same business subject exists in both Candidate and formal Declaration.", "Remove a confirmed subject_ref from candidate_review_points; keep only the Candidate GAP until it is confirmed and sourced."),
    "PROTO-REVIEW-LAYOUT-NONOVERLAP": ("The review surface may cover or damage the primary product workspace.", "Make the desktop surface participate in layout and prove business overlays and feedback remain above it in a browser."),
    "PROTO-REVIEW-OVERLAY-DETECTION": ("Business-overlay detection is missing or topmost resolution is ambiguous.", "Prefer Product Context Events, then declared detection; MutationObserver may only request re-resolution."),
    "PROTO-REVIEW-TARGET-RESOLUTION": ("A review target is not exactly one visible node within CurrentContextRoot.", "Resolve only inside the current context: zero is unresolved and multiple is blocking; never take a global first match."),
    "PROTO-REVIEW-TARGET-MODE-INVALID": ("target_mode is missing, invalid or inapplicable to this subject.", "Declare the correct mode; context_root is only for VIEW/REG, other subjects need selector_exactly_one."),
    "PROTO-REVIEW-WORKSPACE-SCHEMA": ("The review manifest does not meet its declared schema.", "Repair the manifest field at the reported JSON path using the review-workspace schema and bundled example."),
    "PROTO-REVIEW-SUBJECT-UNRESOLVED": ("ReviewPoint.subject_ref does not resolve in the supplied authoritative PRD baseline.", "Define and trace the fact in the current PRD, or keep it as a PROTO-OBS-* Candidate GAP instead of inventing a stable ID."),
    "PROTO-REVIEW-SOURCE-UNRESOLVED": ("ReviewPoint.source_refs cites a source or decision absent from the supplied PRD baseline.", "Add the real SRC/DEC/REQ definition and source register entry, or revoke the confirmed claim."),
    "PROTO-REVIEW-AC-UNRESOLVED": ("ReviewPoint.acceptance_refs cites an AC absent from the supplied PRD baseline.", "Define the AC in the current PRD machine-readable acceptance contract or remove the invalid reference."),
    "PROTO-REVIEW-REF-UNRESOLVED": ("A ReviewPoint actor, precondition, result, boundary, or target reference is absent from the supplied PRD baseline.", "Define and trace the stable ID in the current PRD, or bind unresolved semantics to an owned UNK-* gap."),
    "PROTO-REVIEW-RECORD-PERSISTENCE": ("Review records are not durable or baseline-isolated.", "Key records by baseline+context+point; static HTML must support localStorage and JSON export/import."),
    "PROTO-REVIEW-LANGUAGE-MISMATCH": ("The review manifest and HTML declare different human languages.", "Align manifest.language with html[lang] and the user's language while preserving stable IDs and machine enums."),
    "PROTO-REVIEW-ROLE-PACKET-INCOMPLETE": ("A role lens is a summary/filter rather than a complete start-work packet.", "Complete the product/frontend/backend/qa slot contract and bind unknown semantics to UNK-* instead of inventing decisions."),
    "PROTO-REVIEW-ROLE-APPLICABILITY-MISMATCH": ("Role applicability differs between the manifest and the visible packet.", "Use active with complete slots, or not_affected with empty slots and one visible reason."),
    "PROTO-REVIEW-CONFIRMED-NO-EVIDENCE": ("A confirmed review step has no SRC-* or DEC-* evidence.", "Bind a reviewable source or decision, or downgrade the step and attach an owned UNK-* gap."),
    "PROTO-REVIEW-VERIFICATION-NO-EVIDENCE": ("A review step claims verification without EVD-* or ARUN-* evidence.", "Keep verification_status=not_run, or bind runtime evidence before upgrading the verification level."),
    "PROTO-REVIEW-STATUS-AXIS-HIDDEN": ("A business or verification status is hidden in the manifest instead of shown to human reviewers.", "Render separate human-readable business and verification status axes in every STEP packet."),
    "PROTO-REVIEW-STATUS-AXIS-DRIFT": ("The visible status axis differs from the review manifest.", "Project both status axes from the same STEP record instead of hand-writing HTML values."),
    "PROTO-REVIEW-STATUS-AXIS-DUPLICATE": ("One STEP status axis is rendered more than once and may show conflicting conclusions.", "Render each STEP/axis exactly once from the manifest record and remove stale copies."),
    "PROTO-REVIEW-VERIFICATION-ARUN-UNRESOLVED": ("A claimed browser, integration, accepted or failed status references no ARUN supplied to this gate.", "Keep not_run or provide the referenced ARUN; an invented identifier is not runtime evidence."),
    "PROTO-REVIEW-VERIFICATION-BASELINE-DRIFT": ("The cited ARUN belongs to another baseline version.", "Provide an ARUN whose baseline_version exactly matches the review baseline, or lower the verification claim."),
    "PROTO-REVIEW-VERIFICATION-AC-UNPROVED": ("The ARUN does not cover this STEP's TEST-to-AC contract.", "Bind the STEP to its QA scenarios and provide an ARUN covering the relevant ACs; accepted requires every relevant AC to pass."),
    "PROTO-REVIEW-VERIFICATION-LEVEL-UNPROVED": ("The supplied ARUN environment or conclusion does not support the claimed verification level.", "Downgrade the claim or execute and attach evidence at the required level."),
    "PROTO-REVIEW-MODEL-COVERAGE-AMBIGUOUS": ("The journey leaves state or data-flow coverage ambiguous.", "Reference separate flow/state/data models or explicitly mark the inapplicable dimensions."),
    "PROTO-REVIEW-MODEL-NOT-VISIBLE": ("A referenced flow, state machine, or data flow is absent from the human workspace.", "Render each model with data-review-model and data-review-model-ref instead of hiding it in JSON."),
    "PROTO-REVIEW-MODEL-NA-HIDDEN": ("An inapplicable state or data-flow dimension has no visible reason.", "Expose the reason with data-review-model-na, or keep it active and bind an owned UNK-* gap."),
    "PROTO-REVIEW-SCENARIO-NOT-VISIBLE": ("A TEST-* to AC-* scenario exists only in the manifest.", "Render a locatable acceptance card with data-review-scenario and data-review-acceptance-ref."),
    "PROTO-REVIEW-CONTRACT-REF-HIDDEN": ("A role work packet hides the contracts behind its summary.", "Show the packet contract_refs as visible or expandable source links while keeping the canonical PRD/Truth authoritative."),
    "PROTO-REVIEW-RISK-NOT-TESTED": ("A declared step risk is absent from its TEST/AC coverage.", "Add the matching risk dimension, dual result and evidence from the canonical acceptance contract."),
    "PROTO-REVIEW-MODE-MISSING": ("Review information is flattened into one list or drawer instead of matching the receiver's task.", "Provide the applicable orientation, journey, focus, page and acceptance modes and focus one STEP-* at a time."),
    "PROTO-REVIEW-COMPACT-OVERLAY": ("The compact review surface obscures the product context.", "Use a fullscreen product/review switcher that preserves the current STEP and return target, then verify it in a browser."),
    "PROTO-REVIEW-DESKTOP-SURFACE-DRIFT": ("The desktop review root and manifest disagree on the adaptive surface strategy.", "Bind data-review-desktop-surface=adaptive_by_mode_and_page and do not make one fixed right rail the global default."),
    "PROTO-REVIEW-PAGE-PRESENTATION-MISSING": ("A focused review page has no page-specific presentation contract.", "Declare page_profile, focus_surface, collision_policy and rationale for the VIEW-* and expose the same data-review-* mapping."),
    "PROTO-REVIEW-PAGE-PRESENTATION-DUPLICATE": ("One VIEW-* has competing review presentation definitions.", "Keep one active mapping per VIEW-* and handle viewport changes inside that responsive implementation."),
    "PROTO-REVIEW-PAGE-PRESENTATION-DRIFT": ("The visible page review surface differs from the manifest.", "Align data-review-page-profile, data-review-focus-surface and data-review-collision-policy, then verify width and collisions in a browser."),
    "PROTO-REVIEW-PAGE-PRESENTATION-ORPHAN": ("A page review surface references a missing or unregistered VIEW-*.", "Bind it to a real page-VIEW-* root and remove orphan mappings instead of relying on screenshot coordinates."),
    "PROTO-REVIEW-BASELINE-DRIFT": ("The review workspace and supplied PRD are not the same content baseline.", "Regenerate the projection from the authoritative PRD hash and update human and machine projections in the same CHG-*.") ,
    "PROTO-VISIBLE-COMPARISON-UNESCAPED": ("A visible comparison was parsed as an HTML tag and lost part of its rule text.", "Encode < and > as &lt; and &gt; or assign the copy through textContent, then compare the browser text with the PRD."),
    "PROTO-DYNAMIC-CLASS-POLLUTION": ("Business text is interpolated into a CSS class.", "Keep class names as fixed semantic tokens and write escaped descriptions through textContent."),
    "PROTO-JS-SYNTAX": ("The prototype contains invalid JavaScript.", "Repair the referenced script and verify closing script/body/html tags."),
}
EN_PREFIX_GUIDANCE: tuple[tuple[str, str, str], ...] = (
    ("SPEC-", "The current declaration, scope or evidence needs review.", "Repair the named declaration; keep missing decisions/evidence open instead of inventing authority."),
    ("CUSTOM-", "A project-local validation rule is invalid or unmet.", "Repair the declarative YAML rule; local Python validators are not executed."),
    ("CUST-", "A project-local requirement rule is unmet.", "Repair the referenced artifact contract or have the rule owner revise the local rule."),
    ("AUTH-", "Requirement authority or write ownership is unresolved.", "Create a scoped DEC-CONFLICT-* owned by the accountable decision maker."),
    ("HANDOFF-", "The handoff package is inconsistent with the requirement baseline.", "Align baseline hashes, owners, stable IDs and acceptance references without inventing rules."),
    ("AI-", "An AI capability lacks an applicable runtime governance contract.", "Add input/output, version, permissions, human gate, fallback, evaluation and observability references."),
    ("ACCEPTANCE-", "The acceptance record is invalid or contradicts its conclusion.", "Repair execution context, actual results, evidence, defects and sign-off against the schema."),
    ("PROTO-REVIEW-STEP-ANCHOR", "A review STEP is not uniquely bound to its human work-packet DOM root.", "Bind every manifest STEP to exactly one matching data-review-step and manifest.dom_anchor; remove orphan or duplicate packets."),
    ("PROTO-REVIEW-LENS-", "A role lens has labels or styling but no reachable role projection.", "Read data-review-role, update data-review-active-role on the workspace root, retain related-role navigation and verify it in a browser."),
    ("PROTO-STATIC-CONFLICT", "The static declaration conflicts with the document.", "Provide report content or check interactive pages without --static-report."),
    ("PROTO-CSS-", "CSS pollution may hide or break interactive state.", "Scope visibility styles to their component and data-state; remove global !important pollution."),
    ("PROTO-", "The prototype lacks a testable interaction or state contract.", "Repair the referenced element using stable data-testid/data-action/data-state/data-field and a visible result."),
    ("PRD-", "The PRD lacks a requirement contract needed at this stage.", "Complete confirmed rules, stable IDs, exceptions and acceptance at the referenced location; do not invent values."),
    ("REQ-", "The requirement lifecycle record is incomplete or inconsistent.", "Repair the referenced field while preserving stable IDs, sources, decisions and audit history."),
)


LEGACY_REVIEW_FINDING_PREFIXES = (
    "PROTO-REVIEW-LENS-",
    "PROTO-REVIEW-STEP-ANCHOR",
    "PROTO-REVIEW-PAGE-PRESENTATION-",
)
LEGACY_REVIEW_FINDING_CODES = frozenset({
    "PROTO-REVIEW-ROLE-PACKET-INCOMPLETE",
    "PROTO-REVIEW-ROLE-APPLICABILITY-MISMATCH",
    "PROTO-REVIEW-CONFIRMED-NO-EVIDENCE",
    "PROTO-REVIEW-STATUS-AXIS-HIDDEN",
    "PROTO-REVIEW-STATUS-AXIS-DRIFT",
    "PROTO-REVIEW-STATUS-AXIS-DUPLICATE",
    "PROTO-REVIEW-MODEL-COVERAGE-AMBIGUOUS",
    "PROTO-REVIEW-MODEL-COVERAGE-CONFLICT",
    "PROTO-REVIEW-MODEL-NOT-VISIBLE",
    "PROTO-REVIEW-MODEL-NA-HIDDEN",
    "PROTO-REVIEW-SCENARIO-NOT-VISIBLE",
    "PROTO-REVIEW-CONTRACT-REF-HIDDEN",
    "PROTO-REVIEW-RISK-NOT-TESTED",
    "PROTO-REVIEW-MODE-MISSING",
    "PROTO-REVIEW-MODE-NOT-NAVIGABLE",
    "PROTO-REVIEW-COMPACT-OVERLAY",
    "PROTO-REVIEW-DESKTOP-SURFACE-DRIFT",
})


def _is_legacy_review_finding(code: str) -> bool:
    normalized = code.strip().upper()
    return normalized in LEGACY_REVIEW_FINDING_CODES or any(
        normalized.startswith(prefix) for prefix in LEGACY_REVIEW_FINDING_PREFIXES
    )


def finding_code_match(code: str) -> str:
    """Return exact/family/unknown without pretending an unknown code is known."""
    normalized = code.strip().upper()
    if normalized in LEGACY_REVIEW_FINDING_CODES:
        return "exact"
    if any(normalized.startswith(prefix) for prefix in LEGACY_REVIEW_FINDING_PREFIXES):
        return "family"
    if normalized in FINDING_GUIDANCE or normalized in EN_FINDING_GUIDANCE:
        return "exact"
    if any(normalized.startswith(prefix) for prefix, _cause, _fix in PREFIX_GUIDANCE):
        return "family"
    return "unknown"


def guidance_for(code: str) -> tuple[str, str]:
    if code.startswith("SPEC-CONTENT-"):
        return FINDING_GUIDANCE["SPEC-CONTENT"]
    """Return bounded, deterministic repair guidance for one finding code."""
    if _is_legacy_review_finding(code):
        return (
            "该 finding 属于 5.4.7 Preview 旧评审合同，原工件仍在使用 Journey/STEP/Role/自适应页面模式。",
            "保留完整产品操作，按当前选择的 contextual 抽屉或 tabs 模式对齐上下文和同基线 manifest；不为工具重建业务。",
        )
    if code in FINDING_GUIDANCE:
        return FINDING_GUIDANCE[code]
    for prefix, cause, fix in PREFIX_GUIDANCE:
        if code.startswith(prefix):
            return cause, fix
    return (
        "工件违反了确定性交付合同。",
        "使用 code、artifact 和 ref 修复限定问题，然后重跑同一门禁命令。",
    )


def english_guidance_for(code: str) -> tuple[str, str]:
    if code.startswith("SPEC-CONTENT-"):
        return EN_FINDING_GUIDANCE["SPEC-CONTENT"]
    if _is_legacy_review_finding(code):
        return (
            "This finding belongs to the deprecated 5.4.7 Preview review contract using Journey/STEP/Role or adaptive page modes.",
            "Preserve product behavior and align HTML with its current manifest: contextual drawers or explicitly chosen tabs.",
        )
    if code in EN_FINDING_GUIDANCE:
        return EN_FINDING_GUIDANCE[code]
    for prefix, cause, fix in EN_PREFIX_GUIDANCE:
        if code.startswith(prefix):
            return cause, fix
    return (
        "The artifact violates a deterministic delivery contract.",
        "Use code, artifact and ref to repair only the bounded issue, then rerun the same gate command.",
    )


REPAIR_EXAMPLES: tuple[tuple[str, str], ...] = (
    ("SPEC-REVIEW-LOCATION", "例如先查看现有表格的「模块／调整后行为／验收」列；其他命名人工核对即可。可就地加定位标记，不新增同义章节或授权记录。"),
    ("SPEC-EMPTY-SECTION", "例如「验收」列只有表头时，在原单元格补实际可观察结果；不要为填满表格编造已定规则。"),
    ("PROTO-INLINE-NATIVE-COLLISION", "例如把关闭抽屉绑定到 app.closeDrawer 或 addEventListener；不能不加核对地换成可能关闭浏览器窗口的 window.close。form 同样须明确指向应用函数；修复后点击原入口核对结果。"),
    ("PROTO-CSS-UNREADABLE-TYPE-SCALE", "例如数值旁的小字，先核对实际字号，再调整对应样式，确认放大后数字和单位仍能完整显示。"),
    ("PROTO-CSS-IMPORTANT-POLLUTION", '例如 [aria-invalid="true"] 的错误边框覆盖：核对非法输入变红、纠正后恢复及焦点 outline 仍可见；据实际影响决定保留或调整。'),
    ("SPEC-OPEN-DECISION", "分期期数未决时，合同查询可继续；付款计划生成保持受阻，等待原约定或授权决定。不能默认一期。"),
    ("SPEC-CONTENT-", "先核对原句是否已回答所问边界；若已在引用规则中写清，记录该位置；若未决定，保留未知及影响范围。"),
    ("SPEC-", "只复核 finding.ref 涉及的范围、来源及版本；proposed 不能冒充 confirmed，旧评阅不能证明新基线。"),
    ("INTAKE-SCHEMA", "cp references/templates/requirement-intake-template.yaml intake.yaml，补齐 artifact: requirement_intake、stage: intake、source_refs: [SRC-*]、value_evidence 等必填字段。"),
    ("PROTO-DEMO-SCAFFOLDING-VISIBLE", "删除 <div>验收场景</div> 这类演示文案块，改为真实业务空态文案，如 <p>暂无待办事项</p>。"),
    ("PROTO-VISIBLE-COMPARISON-UNESCAPED", "把可见文案中的 0 < 比例 ≤ 100 写为 0 &lt; 比例 ≤ 100，并在浏览器中核对完整显示。"),
    ("PROTO-NESTED-PRODUCT-IFRAME", "移除 <iframe src=\"child.html\">，把 child.html 的页面迁移为当前文件内的 <section data-testid=\"page-VIEW-CHILD-001\">。"),
    ("PROTO-REMOTE-IFRAME-UNDECLARED", "<iframe src=\"https://partner.example/app\" data-integration-ref=\"INT-PARTNER-001\" data-fallback=\"外部系统不可用时显示重试与跳转\" title=\"合作方系统\" sandbox referrerpolicy=\"no-referrer\"></iframe>"),
    ("PRD-STATE-SEMANTIC-POLLUTION", "| 待处理 | 复检 | 复检中 | —— 下一状态列写业务状态名；API-RISK-RECHECK 移入“动作/接口”列。"),
    ("PRD-DUPLICATE-STABLE-ID-DEFINITION", "在权威定义表中只保留一行 VIEW-RISK-LIST-001；其他章节写“参见 VIEW-RISK-LIST-001”，不要再次填写一行定义。"),
    ("HANDOFF-BINDING-TERM-MISSING", "PRD 正文写“上传道路运输经营许可证后进入审核”，原型对应区域可见文案同样写“道路运输经营许可证”。"),
    ("PRD-CONFIRMED-OPEN-UNKNOWN-CONFLICT", "关闭冲突项：unknowns 中该 key 的 status 改为 closed 并从 open_p0_unknown_ids 移除；或删除 decisions 中同 key 条目改登 UNK-*。"),
    ("HANDOFF-AESTHETIC-UNDECIDED", "存量小迭代写 visual_authority: existing 与 design_lock_ref: prototype.html#design-lock；绿地可写 greenfield_default；品牌化方案再引用 DEC-AESTHETIC-*。"),
    ("HANDOFF-STEP-", "STEP-REPORT-07：入口与责任、输入与权威源、处理与口径、守卫与状态、双结果、事件与责任交接、失败与恢复、追溯与验收八项逐一写明；不适用项显式写“无”。"),
    ("HANDOFF-PRD-STEP-NOT-PACKETED", "在 packet implementation_step_refs 中加入 STEP-REPORT-07，并在 packet 正文引用它；或通过 CHG-* 从本次基线移除。"),
    ("STAGE0-DISPOSITION-MISSING", "为 type: view 的条目补 disposition: inherit_layout（或 adopt_page/rebuild_interaction/reuse_component/discard）。"),
    ("PRD-LANGUAGE", "document_language: zh-CN；将英文结构标题改为中文，保留 REQ/API/字段名原样。"),
    ("PRD-MODULE-SLICE", "### 7.1 授权管理 MOD-AUTH-001；就近写目标、路径、VIEW/FLD/ACT、RULE/STM、METRIC、恢复、AC 与 UNK。"),
    ("PRD-DATA-SUBMISSION", "activated_facets: [data_submission]；补来源映射、校验、提交状态、重试/幂等、审计、口径/时效和对账。"),
    ("PRD-P0-UNKNOWN", "unknowns: [{id: UNK-AUTH-001, priority: P0, status: open, blocks_stage: baseline, owner: 产品负责人, affected_refs: [REQ-AUTH-001]}]"),
    ("PRD-OPEN-P0", "先由 owner 关闭 UNK-*，同步 open_p0_unknown_ids，再重新申请基线门禁。"),
    ("PRD-NONEXACT-ID", "逐条写 AC-AUDIT-001、AC-AUDIT-002、AC-AUDIT-003；不要写 AC-AUDIT-001..003。"),
    ("PROTO-NO-REGION-ANCHOR", "<section data-testid=\"region-REG-COURSE-FILTERS\">...</section>"),
    ("PROTO-BROWSER-EVIDENCE", "python scripts/ai_delivery_spec_cli.py gate --profile prototype --prototype app.html --level L3 --acceptance-run acceptance/ARUN-PROTOTYPE-001.yaml"),
    ("PROTO-DYNAMIC-ANCHOR", "在模板源码直接写 data-action=\"ACT-COURSE-SAVE\"，不要用 'data-' + 'action' 拼接。"),
    ("PROTO-UNHANDLED-ACTION", "<button id=\"save\" data-action=\"ACT-SAVE\">保存</button> 对应 document.querySelector('#save').addEventListener('click', save)。完整例见 examples/action-binding.html，核对实际保存结果。"),
    ("PROTO-ORPHAN-HANDLER", "例如 ACT-COURSE-SAVE 在打开编辑抽屉后才生成：先记录真实入口、动作标识与当前文件证据；未找到时再查遗漏或获准删除，不补隐藏假控件。"),
    ("PROTO-UNREACHABLE-VIEW", "先从详情入口实际打开隐藏抽屉；若证实缺路由，再让 ACT-DETAIL-OPEN 打开 drawer-VIEW-DETAIL，已有动态路径不必重建。"),
    ("PROTO-REVIEW-UIACTION-NAMESPACE", "把 data-action=\"ACT-REVIEW-TOGGLE\" 改为 data-action=\"UIACT-REVIEW-TOGGLE\"。"),
    ("PROTO-DYNAMIC-CLASS-POLLUTION", "使用 class=\"sev sev-high\"；通过 cell.textContent = description 写入已转义说明，不把 description 拼入 class。"),
    ("STAGE0-", "为反推项使用 INV-*，保留 source_ref/location；推断项绑定 review_batch_ref，由责任人批量确认。"),
    ("GATE-", "按 finding.ref 修正输入或配置，然后复制 RETRY 命令重跑。"),
)


def repair_example_for(code: str) -> str:
    if _is_legacy_review_finding(code):
        return "按实际 presentation_mode 同步 HTML 与 manifest；contextual 使用就近抽屉，tabs 才使用三页签，保留原业务操作。"
    for prefix, example in REPAIR_EXAMPLES:
        if code.startswith(prefix):
            return example
    return "按 finding.ref 只修复该项，保留稳定 ID 与来源证据，再重跑门禁。"


def english_repair_example_for(code: str) -> str:
    if _is_legacy_review_finding(code):
        return "Align the chosen presentation_mode, actual HTML and baseline-bound manifest; contextual drawers do not require tabs."
    examples = (
        ("SPEC-REVIEW-LOCATION", "Locate the existing Module / After / Acceptance columns. Review other labels manually or add an in-place locator; do not add duplicate sections or authorization records."),
        ("SPEC-EMPTY-SECTION", "If an Acceptance column only has a header, add the actual observable result in that cell; do not invent a settled rule to fill it."),
        ("PROTO-INLINE-NATIVE-COLLISION", "For example, bind drawer closing to app.closeDrawer or addEventListener; do not blindly substitute window.close, which may close the browser window. Likewise, form must explicitly refer to the application function. Click the original control after repair."),
        ("PROTO-CSS-UNREADABLE-TYPE-SCALE", "For a small unit label, check the computed size and verify that both the number and unit still fit after resizing."),
        ("PROTO-CSS-IMPORTANT-POLLUTION", 'For an [aria-invalid="true"] border override, verify the invalid border, correction/reset and visible focus outline; keep or adjust it based on the observed effect.'),
        ("SPEC-OPEN-DECISION", "If installment terms are undecided, contract lookup can proceed; payment-plan generation waits for the agreement or authorized decision. Do not default to one installment."),
        ("SPEC-CONTENT-", "If a referenced rule already answers the question, record its location; otherwise retain the unknown and its dependent scope."),
        ("PRD-LANGUAGE", "Set document_language: en-US, translate human-facing headings and tables, and keep REQ/API/field names unchanged."),
        ("PRD-DUPLICATE-STABLE-ID-DEFINITION", "Keep one VIEW-RISK-LIST-001 definition row; elsewhere write 'See VIEW-RISK-LIST-001' instead of defining it again."),
        ("PRD-MODULE-SLICE", "Complete MOD-AUTH-001 with goal, paths, VIEW/FLD/ACT, RULE/STATE, METRIC, recovery, AC and UNK references."),
        ("PROTO-NO-REGION-ANCHOR", '<section data-testid="region-REG-COURSE-FILTERS">...</section>'),
        ("PROTO-UNHANDLED-ACTION", "See examples/action-binding.html. Check the unique DOM target and its effect before adding another listener."),
        ("PROTO-ORPHAN-HANDLER", 'If ACT-COURSE-SAVE is generated when the edit drawer opens, record that real path, action and current file evidence first. Investigate absence or approved removal only if still missing; do not add hidden fake controls.'),
        ("PROTO-UNREACHABLE-VIEW", 'Try the real detail entry first. Only if its route is missing, wire ACT-DETAIL-OPEN to drawer-VIEW-DETAIL; do not duplicate an existing dynamic path.'),
        ("PROTO-REVIEW-UIACTION-NAMESPACE", 'Rename data-action="ACT-REVIEW-TOGGLE" to data-action="UIACT-REVIEW-TOGGLE".'),
        ("PROTO-VISIBLE-COMPARISON-UNESCAPED", "Encode comparison characters in authored HTML text, then verify the visible browser copy against the PRD."),
        ("PROTO-DYNAMIC-CLASS-POLLUTION", 'Use class="severity severity-high" and assign the description through cell.textContent.'),
        ("HANDOFF-STEP-", "Complete all eight STEP-* facets; explicitly state none when a facet is not applicable, then align the manifest and packet body."),
        ("HANDOFF-PRD-STEP-NOT-PACKETED", "Assign the STEP-* to one owned packet or remove it through an approved baseline change."),
        ("GATE-", "Repair the input or option named by finding.ref, then copy the RETRY command."),
    )
    for prefix, example in examples:
        if code.startswith(prefix):
            return example
    return "Repair only finding.ref, preserve stable IDs and source evidence, and rerun the gate."


def _contains_cjk(value: str) -> bool:
    return bool(re.search(r"[\u4e00-\u9fff]", value))


def _english_message(item: Finding) -> str:
    if item.message_en:
        return item.message_en
    if not _contains_cjk(item.message):
        return item.message
    if item.message.startswith("存量基线已存在"):
        return f"Inherited baseline issue {item.code}; this run did not introduce a new regression."
    location = item.ref or Path(item.artifact).name
    if item.code == "TRACE-LEDGER-SKIP":
        return f"No traceability sidecar was found beside {location}; bidirectional trace closure was not checked."
    if item.severity == "INFO":
        return f"{item.code}: coverage note at {location}; no contract violation is asserted."
    if item.severity in {"GAP", "WARN"}:
        return f"{item.code}: review needed at {location}; see the cause and next action."
    return f"{item.code} contract failed at {location}."


def localized_finding(item: Finding, language: str) -> dict[str, Any]:
    zh_message = item.message if _contains_cjk(item.message) else f"{item.cause} 技术明细：{item.message}"
    if item.severity == "INFO":
        en_cause = "This is a gate-coverage note, not a contract violation."
        en_fix = "No repair is required; provide the named sidecar or runtime only when stronger assurance is needed."
    else:
        en_cause, en_fix = english_guidance_for(item.code)
    en_message = _english_message(item)
    en_example = (
        "Keep the current result and add the skipped input only if that assurance is required."
        if item.severity == "INFO" else english_repair_example_for(item.code)
    )
    english = language.casefold().startswith("en")
    record = asdict(item)
    record.update({
        "message": en_message if english else zh_message,
        "cause": en_cause if english else item.cause,
        "how_to_fix": en_fix if english else item.how_to_fix,
        "repair_example": en_example if english else item.repair_example,
        "message_zh": zh_message,
        "cause_zh": item.cause,
        "fix_zh": item.how_to_fix,
        "repair_example_zh": item.repair_example,
        "message_en": en_message,
        "cause_en": en_cause,
        "fix_en": en_fix,
        "repair_example_en": en_example,
    })
    if item.code == "SPEC-SEMANTIC-NOT-PROVEN":
        category = item.ref.partition(":")[0]
        if category in SEMANTIC_REVIEW_GUIDANCE:
            _, action_zh = semantic_review_guidance(category)
            _, action_en = semantic_review_guidance(category, "en-US")
            fix_zh = "回到本条 message 标明的范围和位置。" + action_zh
            fix_en = "Return to the scope and location identified in this finding's message. " + action_en
            example_zh = "就地记录本次核对的原句、来源、反例预期与实际结果及当前基线；来源未定位时先定位，不新建虚构规则 ID 或通过记录。"
            example_en = "Record the reviewed statement, source, counterexample expectation and actual result against the current baseline in place. Locate missing sources first; do not invent rule IDs or a passing record."
            record.update(how_to_fix=fix_en if english else fix_zh, fix_zh=fix_zh, fix_en=fix_en,
                          repair_example=example_en if english else example_zh,
                          repair_example_zh=example_zh, repair_example_en=example_en)
    return record


def markdown_headings(raw: str) -> list[tuple[int, str, int]]:
    """Return real Markdown headings while ignoring fenced examples and prose mentions."""
    headings: list[tuple[int, str, int]] = []
    in_fence = False
    offset = 0
    for line in raw.splitlines(keepends=True):
        stripped = line.lstrip()
        if stripped.startswith("```") or stripped.startswith("~~~"):
            in_fence = not in_fence
        elif not in_fence:
            match = re.match(r"^(#{1,6})[ \t]+(.+?)\s*$", line.rstrip("\r\n"))
            if match:
                title = re.sub(r"\s+#+\s*$", "", match.group(2)).strip()
                headings.append((len(match.group(1)), title, offset))
        offset += len(line)
    return headings


def _heading_position(raw: str, patterns: tuple[str, ...], *, last: bool = False) -> int:
    matches = [
        position
        for _level, title, position in markdown_headings(raw)
        if any(re.search(pattern, title, re.I) for pattern in patterns)
    ]
    if not matches:
        return -1
    return max(matches) if last else min(matches)


def _has_heading(raw: str, patterns: tuple[str, ...]) -> bool:
    return any(
        any(re.search(pattern, title, re.I) for pattern in patterns)
        for _level, title, _position in markdown_headings(raw)
    )


def _heading_language(title: str) -> str:
    cleaned = re.sub(r"`[^`]+`", " ", title)
    cleaned = re.sub(r"\b(?:GET|POST|PUT|PATCH|DELETE|API|SDK|AI|SQL|JSON|YAML)\b", " ", cleaned, flags=re.I)
    cleaned = re.sub(
        r"\b(?:REQ|ROLE|MOD|FLOW|VIEW|REG|ACT|FLD|STM|STATE|RULE|API|EVT|INT|AC|TEST|EVD|UNK)-[A-Z0-9-]+\b",
        " ", cleaned, flags=re.I,
    )
    cjk = len(re.findall(r"[\u4e00-\u9fff]", cleaned))
    latin_words = len(re.findall(r"\b[A-Za-z]{2,}\b", cleaned))
    if cjk >= 2 and latin_words >= 2:
        return "mixed"
    if cjk >= 2:
        return "zh"
    if latin_words >= 2:
        return "en"
    return "neutral"


def _module_slices(raw: str) -> dict[str, str]:
    headings = markdown_headings(raw)
    slices: dict[str, str] = {}
    for index, (level, title, start) in enumerate(headings):
        module_match = re.search(r"\bMOD-[A-Z0-9-]+\b", title, re.I)
        if not module_match:
            continue
        end = len(raw)
        for next_level, _next_title, next_start in headings[index + 1:]:
            if next_level <= level:
                end = next_start
                break
        slices[module_match.group(0).upper()] = raw[start:end]
    return slices


class Gate(PRDChecks, PrototypeChecks, HandoffChecks):
    progress = False

    def checkpoint(self, path: Path, **record) -> None:
        if self.progress:
            print("ADS:" + json.dumps({"artifact": str(path), **record}), file=sys.stderr, flush=True)

    def __init__(self) -> None:
        self._cache: dict[Path, str] = {}
        self._input_errors: dict[Path, InputReadError] = {}
        self.read_counts: Counter[str] = Counter()
        self.findings: list[Finding] = []
        self.metrics: dict[str, Any] = {}
        self.prototype_acceptance_refs: set[str] = set()
        self.prototype_acceptance_by_path: dict[Path, set[str]] = {}
        self.acceptance_documents: dict[Path, dict] = {}
        self.acceptance_registers: dict[Path, dict] = {}
        self.prototype_baseline_signatures: Counter[tuple[str, str, str]] = Counter()
        self.prototype_inherited_findings = 0
        self.review_workspace_contracts: list[tuple[Path, dict[str, Any]]] = []
        self.review_workspace_legacy_paths: set[Path] = set()

    def read(self, path: Path) -> str:
        key = path.resolve()
        if key in self._input_errors:
            raise self._input_errors[key]
        if key not in self._cache:
            try:
                self.checkpoint(key, phase="read")
                self._cache[key] = read_utf8_input(key)
            except InputReadError as exc:
                self._input_errors[key] = exc
                self.add("BLOCK", exc.code, key, exc.detail, "input",
                         message_en=exc.detail)
                self.metrics["input_errors"] = [
                    {"artifact": str(error.path), "code": error.code, "detail": error.detail,
                     "content_checked": False} for error in self._input_errors.values()
                ]
                raise
            self.read_counts[str(key)] += 1
        return self._cache[key]

    def add(
        self,
        severity: str,
        code: str,
        path: Path,
        message: str,
        ref: str = "",
        *,
        affected_consumers: tuple[str, ...] = (),
        related_refs: tuple[str, ...] = (),
        binding_source_refs: tuple[str, ...] = (),
        message_en: str = "",
    ) -> None:
        # A failed read is an input diagnosis, not missing business content.
        if path.resolve() in self._input_errors and not code.startswith("GATE-INPUT-"):
            return
        signature = (code, ref, message)
        if severity == "BLOCK" and code.startswith("PROTO-") and self.prototype_baseline_signatures[signature] > 0:
            self.prototype_baseline_signatures[signature] -= 1
            severity = "GAP"
            message = f"存量基线已存在，本次未新增：{message}"
            self.prototype_inherited_findings += 1
            self.metrics["prototype_inherited_findings"] = self.prototype_inherited_findings
        if severity == "INFO":
            cause = "这是门禁覆盖范围说明，不代表工件违反交付合同。"
            how_to_fix = "无需修复；需要更强保证时，按该说明提供对应侧车或运行环境。"
            repair_example = "保留当前 PASS/GAP/BLOCK 结论，另行补充被跳过检查所需输入。"
        else:
            cause, how_to_fix = guidance_for(code)
            repair_example = repair_example_for(code)
        self.checkpoint(path, severity=severity, code=code, message=message, ref=ref)
        self.findings.append(Finding(
            severity=severity,
            code=code,
            artifact=str(path),
            message=message,
            ref=ref,
            cause=cause,
            how_to_fix=how_to_fix,
            repair_example=repair_example,
            affected_consumers=affected_consumers,
            related_refs=related_refs,
            binding_source_refs=binding_source_refs,
            message_en=message_en,
        ))

    @staticmethod
    def _frontmatter(raw: str) -> dict[str, Any]:
        match = re.match(r"\A---\s*\n(.*?)\n---\s*\n", raw, re.S)
        if not match:
            return {}
        try:
            loaded = yaml.safe_load(match.group(1)) or {}
        except yaml.YAMLError:
            return {}
        return loaded if isinstance(loaded, dict) else {}

    def _check_semantics(self, path: Path, raw: str) -> None:
        for item in run_semantic_checks(raw, document=path):
            self.add(item.severity, item.code, path, item.message, item.ref)

    @staticmethod
    def _tag_source(raw: str) -> str:
        return "\n".join(re.findall(r"<[A-Za-z][^>]*>", raw, re.S))

    @staticmethod
    def _yaml_document(path: Path, raw: str) -> tuple[dict[str, Any] | None, str | None]:
        try:
            value = yaml.safe_load(raw)
        except yaml.YAMLError as exc:
            return None, f"{path.name} 不是有效 YAML：{input_error_detail(exc)}"
        if not isinstance(value, dict):
            return None, f"{path.name} 顶层必须是对象"
        return value, None

    @staticmethod
    def _sha256(raw: str) -> str:
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()

    def check_requirement(self, path: Path) -> None:
        before = len(self.findings)
        try:
            raw = self.read(path)
            if path.suffix.casefold() in {".md", ".markdown"}:
                self.add("BLOCK", "REQ-FORMAT", path,
                         "Markdown 需求卡或 PRD 请改用 --profile prd --prd <文件>。",
                         "requirement",
                         message_en="For a Markdown requirement card or PRD, use --profile prd --prd <file>.")
                return
            document = yaml.safe_load(raw)
        except (OSError, UnicodeError, yaml.YAMLError) as exc:
            self.add("BLOCK", "REQ-PARSE", path, f"requirement register cannot be read as YAML: {exc}")
            return
        if not (isinstance(document, dict) and "requirements" in document):
            # Single-requirement intake cards route to the intake contract instead of
            # being rejected by the register schema's unrelated field list.
            schema = json.loads(INTAKE_SCHEMA.read_text(encoding="utf-8"))
            errors = sorted(
                Draft202012Validator(schema, format_checker=FormatChecker()).iter_errors(document),
                key=lambda item: tuple(str(part) for part in item.path),
            )
            for error in errors:
                location = ".".join(str(part) for part in error.path) or "<root>"
                self.add("BLOCK", "INTAKE-SCHEMA", path, error.message, location)
            if not errors and isinstance(document, dict):
                self.metrics["requirements"] = 1
            return
        schema = json.loads(REGISTER_SCHEMA.read_text(encoding="utf-8"))
        errors = sorted(
            Draft202012Validator(schema, format_checker=FormatChecker()).iter_errors(document),
            key=lambda item: tuple(str(part) for part in item.path),
        )
        for error in errors:
            location = ".".join(str(part) for part in error.path) or "<root>"
            self.add("BLOCK", "REQ-SCHEMA", path, error.message, location)
        if not isinstance(document, dict):
            return
        requirements = document.get("requirements", [])
        if not isinstance(requirements, list):
            return
        ids = [item.get("id") for item in requirements if isinstance(item, dict)]
        known = set(ids)
        acceptance_evidence = {
            item.get("requirement_ref")
            for item in document.get("audit_log", []) or []
            if isinstance(item, dict)
            and item.get("action") in {"accepted", "closed", "acceptance_signed"}
            and item.get("evidence_refs")
        }
        for duplicate in sorted(item for item, count in Counter(ids).items() if item and count > 1):
            self.add("BLOCK", "REQ-DUPLICATE-ID", path, "requirement ID is duplicated", duplicate)
        for item in requirements:
            if not isinstance(item, dict):
                continue
            req_id = str(item.get("id", "<unknown>"))
            stage = item.get("stage")
            if stage in {"baselined", "change_requested", "acceptance", "accepted", "closed"}:
                for key, code in (("behavior_refs", "REQ-NO-BEHAVIOR"), ("acceptance_refs", "REQ-NO-AC")):
                    if not item.get(key):
                        self.add("BLOCK", code, path, f"{stage} requirement has no {key}", req_id)
            if stage in {"accepted", "closed"} and item.get("id") not in acceptance_evidence:
                self.add("BLOCK", "REQ-NO-EVIDENCE", path, f"{stage} requirement has no signed acceptance audit with evidence", req_id)
            for dependency in item.get("dependency_refs", []) or []:
                if dependency not in known:
                    self.add("BLOCK", "REQ-ORPHAN-DEPENDENCY", path, "dependency does not resolve in the register", f"{req_id}->{dependency}")
        for edge in document.get("dependency_edges", []) or []:
            if not isinstance(edge, dict):
                continue
            source, target = edge.get("from_ref"), edge.get("to_ref")
            if source not in known or target not in known:
                self.add("BLOCK", "REQ-OPEN-EDGE", path, "dependency edge is not requirement-closed", f"{source}->{target}")
        self.metrics["requirements"] = len(requirements)
        if not any(item.severity == "BLOCK" for item in self.findings[before:]):
            self.acceptance_registers[path.resolve()] = document

    def check_register_sidecar(self, path: Path) -> None:
        """Validate only current-schema requirement registers; legacy drafts stay advisory."""
        try:
            document = yaml.safe_load(self.read(path))
        except (OSError, UnicodeError, yaml.YAMLError) as exc:
            self.add("INFO", "REQ-REGISTER-SIDECAR-SKIP", path, f"侧车产物无法按 YAML 解析，跳过登记册语义校验：{exc}")
            return
        schema = json.loads(REGISTER_SCHEMA.read_text(encoding="utf-8"))
        errors = sorted(
            Draft202012Validator(schema, format_checker=FormatChecker()).iter_errors(document),
            key=lambda item: tuple(str(part) for part in item.path),
        )
        if errors:
            first = errors[0]
            location = ".".join(str(part) for part in first.path) or "<root>"
            self.add(
                "INFO", "REQ-REGISTER-SIDECAR-SKIP", path,
                f"侧车产物不符合当前登记册 schema（可能为旧格式草稿），跳过登记册语义校验：{location}: {first.message}",
            )
            return
        before = len(self.findings)
        run_sidecar_validator(self, "validate_requirement_register.py", path, "REQ-REGISTER-SIDECAR")
        if not any(item.severity == "BLOCK" for item in self.findings[before:]):
            self.acceptance_registers[path.resolve()] = document


def resolve_output_language(gate: Gate, requested: str) -> str:
    if requested != "auto":
        return requested
    for path, raw in gate._cache.items():
        metadata = Gate._frontmatter(raw)
        if not metadata and path.suffix.casefold() in {".yaml", ".yml", ".json"}:
            try:
                loaded = json.loads(raw) if path.suffix.casefold() == ".json" else yaml.safe_load(raw)
                metadata = loaded if isinstance(loaded, dict) else {}
            except (json.JSONDecodeError, yaml.YAMLError):
                metadata = {}
        declared = str(metadata.get("document_language", "")).casefold()
        if declared.startswith("en"):
            return "en-US"
        if declared.startswith("zh"):
            return "zh-CN"
        html_lang = re.search(r"<html\b[^>]*\blang\s*=\s*['\"]([^'\"]+)", raw, re.I)
        if html_lang:
            return "en-US" if html_lang.group(1).casefold().startswith("en") else "zh-CN"
    combined = "\n".join(gate._cache.values())
    cjk_count = len(re.findall(r"[\u4e00-\u9fff]", combined))
    english_words = len(re.findall(r"\b[A-Za-z]{3,}\b", combined))
    return "en-US" if english_words >= 20 and cjk_count < 20 else "zh-CN"


def result_payload(gate: Gate, profile: str, retry_command: str = "", output_language: str = "zh-CN") -> dict[str, Any]:
    blocks = sum(item.severity == "BLOCK" for item in gate.findings)
    p0_unknowns = sum(item.severity == "P0_UNKNOWN" for item in gate.findings)
    gaps = sum(item.severity == "GAP" for item in gate.findings)
    code = 2 if blocks else 3 if p0_unknowns else 1 if gaps else 0
    rendered_findings = [localized_finding(item, output_language) for item in gate.findings]
    consumed_browser_evidence = bool(gate.metrics.get("prototype_browser_evidence"))
    english = output_language.casefold().startswith("en")
    input_blocked = bool(gate._input_errors) or any(
        f.code in {"GATE-NOT-FILE", "GATE-MISSING-INPUT", "PRD-FRONTMATTER", "PRD-FORMAT", "REQ-FORMAT", "REQ-PARSE"} for f in gate.findings)
    coverage = (
        "Deterministic static gate; it does not invoke a browser, LLM or sub-agent"
        if english else "确定性静态门禁；不调用浏览器、LLM 或子 Agent"
    )
    if consumed_browser_evidence:
        coverage += (
            "; applicable browser execution records and evidence references were checked; acceptance is a separate conclusion"
            if english else "；已校验适用的浏览器执行记录及证据引用，验收接受另行判断"
        )
    if "result_comparison" in gate.metrics:
        coverage += (" / External result pair only. Provenance and execution not verified."
                     if english else "。另比对所给文件，不证明业务依据或执行来源。")
    if input_blocked:
        label = "Input checks blocked; unread/unparsed content remains unverified" if english else "输入检查受阻；未读取或解析的内容仍未检查"
    else:
        label = "Static checks complete; not business acceptance" if english else "静态检查完成；不代表业务验收通过"
        if gate.metrics.get("static_report", {}).get("applied"):
            label += (". Report figures and metric definitions were not verified."
                      if english else "。未复算报告数值或核实统计口径。")
    return {
        "status": STATUSES[code],
        "profile": profile,
        "output_language": output_language,
        "summary": {"blockers": blocks, "p0_unknowns": p0_unknowns, "gaps": gaps, "findings": len(gate.findings)},
        "assessment": {"kind": "input_error" if input_blocked else "static_check", "label": label},
        "coverage": coverage,
        "not_proven": not_proven_for(gate, output_language),
        "retry_command": retry_command,
        "metrics": {**gate.metrics, "input_read_counts": dict(gate.read_counts)},
        "findings": rendered_findings,
        "exit_code": code,
    }


def diagnostic_roots(findings: list[Finding], limit: int) -> tuple[list[tuple[Finding, int]], int]:
    """Compact repeated diagnostics; independent open decisions stay visible."""
    first, counts, order = {}, {}, []
    for item in findings:
        key = (item.severity, item.code, item.artifact, item.ref if item.code == "SPEC-OPEN-DECISION" else "")
        if key not in first:
            first[key] = item
            order.append(key)
        elif _representative_ref_score(item.ref) > _representative_ref_score(first[key].ref):
            first[key] = item
        counts[key] = counts.get(key, 0) + 1
    selected = order[:max(limit, 0)]
    return [(first[code], counts[code]) for code in selected], len(order)


def _representative_ref_score(ref: str) -> int:
    """Rank a real stable reference above blank, shell or interpolation examples."""
    value = str(ref or "").strip()
    if not value:
        return 0
    if re.search(r"\$\{[^}]+\}|<[^>]+>|\{[^{}]+\}", value):
        return 1
    return 2


def run_sidecar_validator(gate: Gate, script: str, path: Path, code: str, extra: list[str] | None = None) -> None:
    # Sidecars obey the same text-input boundary before a separate CLI reads them.
    gate.read(path)
    result = subprocess.run(
        [sys.executable, str(VALIDATOR_DIR / script), str(path), *(extra or [])],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
        env=validation_environment(),
    )
    if result.returncode == 0:
        return
    lines = [line.removeprefix("FAIL: ") for line in result.stdout.splitlines() if line.startswith("FAIL: ")]
    if not lines:
        lines = [line for line in (result.stdout.strip() or result.stderr.strip()).splitlines() if line]
    for line in lines[:10] or [f"{script} 校验失败"]:
        gate.add("BLOCK", code, path, line)


def collect_acceptance_claims(gate: Gate, paths: list[Path], baseline: Path | None = None) -> dict[str, dict[str, Any]]:
    """Keep record identity, results and evidence context together at every consumer."""
    from validate_acceptance_run import receipt_scope
    claims, seen_ids, seen_paths = {}, {}, set()
    for path in paths:
        path = path.resolve()
        if path in seen_paths:
            continue
        seen_paths.add(path)
        if not path.is_file():
            gate.add("BLOCK", "GATE-NOT-FILE", path, "input does not exist or is not a file", "acceptance-run")
            continue
        before = len(gate.findings)
        _, browser, conclusive = gate.check_acceptance_run(path, baseline)
        document = gate.acceptance_documents.get(path, {})
        run_id = str(document.get("run_id", "")).upper()
        if run_id in seen_ids:
            claims.pop(run_id, None)
            gate.add("BLOCK", "ACCEPTANCE-DUPLICATE-RUN", path,
                     f"同一 ARUN 编号由多个文件声明：{seen_ids[run_id]} / {path}；核对真实记录并仅提供本次适用的一份，不能按输入顺序覆盖", run_id)
            continue
        if re.fullmatch(r"ARUN-[A-Z0-9-]+", run_id):
            seen_ids[run_id] = path
        if any(item.severity == "BLOCK" for item in gate.findings[before:]):
            continue
        outcomes = acceptance_results(document)
        claims[run_id] = {
            **outcomes, "path": path, "items": document["items"], "item_count": len(document["items"]),
            "browser": browser, "integration": execution_environment(document)[1],
            "conclusive": conclusive, "conclusion": document["conclusion"],
            "baseline_version": str(document["baseline_version"]),
        }
    receipt_rows = {key: receipt_scope(gate.acceptance_documents[claim["path"]], claim["path"])
                    for key, claim in claims.items()}
    if any(receipt_rows.values()):
        gate.metrics["acceptance_receipt_scope"] = receipt_rows
    else:
        gate.metrics.pop("acceptance_receipt_scope", None)
    gate.metrics["acceptance_run_items"] = sum(item["item_count"] for item in claims.values())
    gate.metrics["acceptance_run_evidenced_acs"] = len(summarize_acceptance_claims(list(claims.values()))["passed_acs"])
    return claims


def check_browser_coverage(gate: Gate, claims: dict[str, dict[str, Any]], level: str, fallback_baseline: str = "") -> bool:
    """Coverage is per current prototype and AC; simulation or sign-off cannot fill it."""
    complete = []
    scopes = {}
    occurrences = Counter()
    for path, required_acs in gate.prototype_acceptance_by_path.items():
        versions = {str(doc.get("baseline", {}).get("version", ""))
                    for source, doc in gate.review_workspace_contracts if source.resolve() == path}
        versions.discard("")
        if len(versions) > 1:
            complete.append(False)
            if level in {"L3", "L4"}:
                gate.add("GAP", "PROTO-BROWSER-EVIDENCE-INCOMPLETE", path, "当前原型存在多个基线声明，先核对适用版本", "baseline")
            continue
        expected = next(iter(versions), fallback_baseline)
        scopes[path] = (expected, required_acs)
        occurrences.update((expected, ac) for ac in required_acs)

    for path, (expected, required_acs) in scopes.items():
        applicable = [item for item in claims.values() if expected and item["baseline_version"] == expected]
        passed = summarize_acceptance_claims(applicable)["browser_passed_acs"]
        missing = required_acs - passed
        # Legacy run items identify an AC and version, but carry no prototype path.
        ambiguous = {ac for ac in required_acs & passed if occurrences[(expected, ac)] > 1}
        complete.append(bool(required_acs) and bool(expected) and not missing and not ambiguous)
        if ambiguous and level in {"L3", "L4"}:
            gate.add("GAP", "PROTO-BROWSER-EVIDENCE-INCOMPLETE", path,
                     "同版多个原型共用验收编号；现有记录无法按入口归属。核对各入口原始操作，也可分别提供该原型及对应运行记录单独检查。",
                     ", ".join(sorted(ambiguous)))
        if level in {"L3", "L4"} and (missing or not required_acs or not expected):
            code = "PROTO-BROWSER-EVIDENCE-INCOMPLETE" if claims else "PROTO-BROWSER-EVIDENCE-MISSING"
            gate.add("GAP", code, path,
                     f"当前原型的浏览器执行证据未完整覆盖；基线={expected or '未声明'}。模拟、未执行项及其他基线不能补齐。已执行但未签署不等于未执行；验收接受另行判断。",
                     ", ".join(sorted(missing)) or "AC mapping missing")
    return bool(complete) and all(complete)


def _result_rows(path: Path, text: str):
    """Read explicit external observations. Never execute material from a PRD."""
    def invalid(_):
        raise ValueError("non-finite number")

    def unique(pairs):
        if len(dict(pairs)) != len(pairs):
            raise ValueError("duplicate key")
        return dict(pairs)

    if not text.strip():
        raise ValueError("empty observation")
    if path.suffix.lower() == ".csv":
        return list(csv.reader(io.StringIO(text, newline=""), strict=True))
    if path.suffix.lower() != ".json":
        raise ValueError("unsupported type")
    result = json.loads(text, parse_float=Decimal, parse_int=Decimal, parse_constant=invalid,
                        object_pairs_hook=unique)
    if not isinstance(result, (list, dict)):
        raise ValueError("expected an array or object")
    return result


def _different(left, right):
    # Python's ordinary equality treats False and 0 as equivalent.
    if type(left) is not type(right):
        return True
    if isinstance(left, dict):
        return left.keys() != right.keys() or any(_different(v, right[k]) for k, v in left.items())
    if isinstance(left, list):
        return len(left) != len(right) or any(_different(x, y) for x, y in zip(left, right))
    return left != right


def compare_result(gate, expected: Path, actual: Path):
    """Compare only the supplied pair, independently of structural findings."""
    info = gate.metrics["result_comparison"] = {
        "expected": expected.name, "actual": actual.name, "outcome": "not_checked",
    }
    try:
        if (not all(p.is_file() for p in (expected, actual)) or expected.samefile(actual)
                or expected.suffix.lower() != actual.suffix.lower()):
            raise ValueError("invalid input pair")
        left, right = (_result_rows(p, gate.read(p)) for p in (expected, actual))
        mismatch = _different(left, right)
        position = ""
        if mismatch and isinstance(left, list) and isinstance(right, list):
            index = next((i for i, (x, y) in enumerate(zip(left, right)) if _different(x, y)),
                         min(len(left), len(right)))
            position = f" #{index + 1} ({len(left)} / {len(right)})"
    except (ValueError, OSError, csv.Error, RecursionError, InvalidOperation):
        gate.add("BLOCK", "RESULT-INPUT", actual, "预期与实读须来自两个可读的同格式文件。请检查 CSV 或 JSON。",
                 expected.name, message_en="Provide distinct UTF-8 CSV files or JSON objects/arrays of the same format.")
        return
    info["outcome"] = "different" if mismatch else "equal"
    if mismatch:
        gate.add("BLOCK", "RESULT-MISMATCH", actual, "实读与独立预期不符。按同一输入核对首次差异。"+position,
                 expected.name, message_en="Observed output differs from the reference. First difference"+position)
    else:
        gate.add("INFO", "RESULT-EQUAL", actual, "本次所给结果相同。未验证预期来源、实际操作或其他样本。",
                 expected.name, message_en="The supplied pair matches. Source, execution and other cases remain unverified.")


def _run_checks(gate: Gate, args, required: tuple[str, ...], explicit_prototype_handoff: bool) -> None:
    gate.prototype_auto_level = args.level == "auto" and not args.require_review_workspace
    gate.standalone_preview = (
        gate.prototype_auto_level and args.profile == "prototype" and not explicit_prototype_handoff
        and not (args.prototype_baseline or args.acceptance_run or args.manifest or args.review_runtime_evidence)
    )
    prototype_level = "L2" if args.level == "auto" else args.level
    if args.prototype_baseline:
        if not args.prototype_baseline.is_file():
            gate.add("BLOCK", "GATE-NOT-FILE", args.prototype_baseline, "prototype baseline does not exist or is not a file", "prototype-baseline")
        else:
            baseline_gate = Gate()
            baseline_gate.prototype_auto_level = gate.prototype_auto_level
            gate.checkpoint(args.prototype_baseline, phase="baseline")
            baseline_gate.check_prototype(args.prototype_baseline, prototype_level)
            gate.prototype_baseline_signatures = Counter(
                (item.code, item.ref, item.message)
                for item in baseline_gate.findings
                if item.severity == "BLOCK" and item.code.startswith("PROTO-")
                and not (args.require_review_workspace and item.code.startswith("PROTO-REVIEW-"))
            )
            baseline_raw = baseline_gate.read(args.prototype_baseline)
            gate.metrics.update({
                "prototype_baseline": str(args.prototype_baseline),
                "prototype_baseline_sha256": gate._sha256(baseline_raw),
                "prototype_baseline_blockers": sum(gate.prototype_baseline_signatures.values()),
                "prototype_inherited_findings": 0,
            })
    # A combined ready handoff uses the same declared work scope as its
    # standalone checker. Do not let an unrelated open decision block it.
    packet_scope = ()
    if args.manifest and args.prd:
        packet_scope = gate.ready_handoff_scope(args.manifest, args.prd)
    for name in required:
        value = getattr(args, name)
        values = value if name == "prototype" and isinstance(value, list) else [value]
        if not value:
            message = f"--{name} is required for profile={args.profile}"
            if args.profile == "handoff" and name == "prototype":
                gate.add("BLOCK", "GATE-MISSING-INPUT", Path("<input>"),
                         message + "。本项对照 PRD 与原型。约定只交需求文档时使用 --profile prd；已有 Agent 交接清单用 --profile agent_handoff。",
                         name, message_en=message + ". This profile compares both artifacts. Use --profile prd for a PRD alone, or --profile agent_handoff to check an existing manifest.")
                continue
            gate.add("BLOCK", "GATE-MISSING-INPUT", Path("<input>"), message, name)
            continue
        for item in values:
            if not item.is_file():
                gate.add("BLOCK", "GATE-NOT-FILE", item, "input does not exist or is not a file", name)
            elif name == "requirement":
                gate.check_requirement(item)
            elif name == "prd":
                gate.check_prd(item, args.level,
                               stage="implementation" if packet_scope else args.stage,
                               scope_refs=tuple(args.scope_ref) or packet_scope)
            elif name == "inventory":
                gate.check_stage0(item)
            elif name == "manifest":
                gate.check_agent_handoff(item)
            else:
                gate.checkpoint(item, phase="prototype")
                gate.check_prototype(item, prototype_level)
    if args.manifest and "manifest" not in required:
        if not args.manifest.is_file():
            gate.add("BLOCK", "GATE-NOT-FILE", args.manifest, "input does not exist or is not a file", "manifest")
        else:
            gate.check_agent_handoff(args.manifest)
    if args.inventory and "inventory" not in required:
        if not args.inventory.is_file():
            gate.add("BLOCK", "GATE-NOT-FILE", args.inventory, "input does not exist or is not a file", "inventory")
        else:
            gate.check_stage0(args.inventory)
    valid_prd = args.prd if args.prd and args.prd.is_file() else None
    valid_prototypes = [path for path in (args.prototype or []) if path.is_file()]
    registers = list(args.register or [])
    if valid_prd and args.acceptance_run and args.requirement and "requirement" not in required:
        registers.append(args.requirement)
    for register in registers:
        if not register.is_file():
            gate.add("BLOCK", "GATE-NOT-FILE", register, "input does not exist or is not a file", "register")
        else:
            gate.check_register_sidecar(register)
    if args.review_record:
        if not args.review_record.is_file():
            gate.add("BLOCK", "GATE-NOT-FILE", args.review_record, "input does not exist or is not a file", "review-record")
        else:
            run_sidecar_validator(gate, "validate_review_record.py", args.review_record, "REVIEW-RECORD-SIDECAR")
    if args.profile in {"prd", "full"} and valid_prd:
        ledgers = sorted(valid_prd.parent.glob("*ledger*.y*ml"))
        if ledgers:
            run_sidecar_validator(gate, "validate_traceability_ledger.py", ledgers[0], "TRACE-LEDGER-SIDECAR")
        else:
            gate.add("INFO", "TRACE-LEDGER-SKIP", valid_prd, "未在 PRD 同目录发现追溯矩阵 ledger 侧车，跳过双向追溯闭合校验")
    if args.profile in {"prototype", "handoff", "full"}:
        for prototype_path in valid_prototypes:
            marker = re.search(r'data-ia-skeleton="([^"]+)"', gate.read(prototype_path))
            if not marker:
                if gate.metrics.get("static_report", {}).get("applied"):
                    continue
                gate.add("INFO", "PROTO-IA-SKELETON-SKIP", prototype_path, "原型未声明 IA skeleton 标记，跳过 IA 骨架校验")
                continue
            skeleton = prototype_path.parent / marker.group(1)
            if not skeleton.is_file():
                gate.add("BLOCK", "PROTO-IA-SKELETON-NOT-FILE", prototype_path, "IA skeleton 标记引用的文件不存在", marker.group(1))
            else:
                run_sidecar_validator(
                    gate, "validate_ia_skeleton.py", skeleton, "PROTO-IA-SKELETON",
                    extra=["--level", prototype_level],
                )
    if (args.profile in {"handoff", "full"} or explicit_prototype_handoff) and valid_prd and valid_prototypes:
        gate.check_handoff(valid_prd, valid_prototypes, prototype_level)
    if args.profile in {"handoff", "full"} and valid_prd and args.manifest and args.manifest.is_file():
        gate.check_manifest_prd_binding(valid_prd, args.manifest)
        gate.check_review_manifest_binding(args.manifest)
    acceptance_claims = collect_acceptance_claims(gate, args.acceptance_run or [], args.prd)
    # Keep failures, mixed baselines, unread records and unchecked mappings visible.
    pending = []
    for version in sorted({row["baseline_version"] for row in acceptance_claims.values()}):
        rows = {k: row for k, row in acceptance_claims.items() if row["baseline_version"] == version}
        approved = summarize_acceptance_claims(list(rows.values()))["accepted_acs"]
        by_ac = {}
        for rid, row in rows.items():
            for item in row["items"]:
                ac = item["acceptance_ref"].upper()
                if ac not in approved:
                    by_ac.setdefault(ac, []).append(f"{rid}/{item['id']}={item['result']}")
        pending.extend(dict(baseline=version, ac=ac, records=records) for ac, records in by_ac.items())
    if args.acceptance_run:
        gate.metrics["acceptance_outstanding"] = pending
        gate.metrics["acceptance_signed_runs"] = sorted(k for k, row in acceptance_claims.items() if row["conclusive"])
    conclusive_evidence = (bool(acceptance_claims) and not pending
                           and len(acceptance_claims) == len({p.resolve() for p in args.acceptance_run or []})
                           and not gate.metrics.get("acceptance_unchecked_pairs")
                           and not gate.metrics.get("acceptance_unbound_runs")
                           and not any(item.get("identifier_conflicts")
                                       for items in gate.metrics.get("acceptance_receipt_scope", {}).values()
                                       for item in items))
    for review_path, review_document in gate.review_workspace_contracts:
        expected_baseline_version = str((review_document.get("baseline") or {}).get("version", ""))
        if str(review_document.get("schema_version", "")) in {"5.4.7-final", "5.4.8"}:
            for point in review_document.get("review_points", []) or []:
                if not isinstance(point, dict):
                    continue
                status = str(point.get("verification_status", "not_run")).casefold()
                if status not in {"passed", "failed"}:
                    continue
                point_ref = str(point.get("ref", "RVP-UNKNOWN"))
                claimed_runs = {
                    str(item).upper() for item in point.get("evidence_refs", []) or []
                    if str(item).upper().startswith("ARUN-")
                }
                resolved = [acceptance_claims[item] for item in claimed_runs if item in acceptance_claims]
                if not claimed_runs or len(resolved) != len(claimed_runs):
                    missing = sorted(claimed_runs - set(acceptance_claims)) or ["ARUN-* missing"]
                    gate.add(
                        "BLOCK", "PROTO-REVIEW-VERIFICATION-ARUN-UNRESOLVED", review_path,
                        "ReviewPoint 验证状态引用的 ARUN 未随本次门禁提供",
                        f"{point_ref}: {', '.join(missing)}",
                        affected_consumers=("product", "frontend", "backend", "qa", "coding_agent"),
                    )
                    continue
                drifted_runs = sorted(
                    run_id for run_id in claimed_runs
                    if acceptance_claims[run_id]["baseline_version"] != expected_baseline_version
                )
                if drifted_runs:
                    gate.add(
                        "BLOCK", "PROTO-REVIEW-VERIFICATION-BASELINE-DRIFT", review_path,
                        "ReviewPoint 引用的 ARUN 不属于当前 review baseline version",
                        f"{point_ref}: {', '.join(drifted_runs)}",
                        affected_consumers=("product", "frontend", "backend", "qa", "coding_agent"),
                    )
                    continue
                required_acs = {
                    str(item).upper() for item in point.get("acceptance_refs", []) or []
                    if str(item).upper().startswith("AC-")
                }
                summary = summarize_acceptance_claims(resolved)
                covered_acs = summary["covered_acs"]
                if not required_acs or not required_acs <= covered_acs:
                    missing = required_acs - covered_acs
                    gate.add(
                        "BLOCK", "PROTO-REVIEW-VERIFICATION-AC-UNPROVED", review_path,
                        "ARUN 没有覆盖当前 ReviewPoint 的 AC，不能用无关证据升级验证状态",
                        f"{point_ref}: {', '.join(sorted(missing or required_acs)) or 'AC-* missing'}",
                        affected_consumers=("product", "frontend", "backend", "qa", "coding_agent"),
                    )
                    continue
                supported_acs = (
                    summary["passed_acs"]
                    if status == "passed" else
                    summary["failed_acs"]
                )
                supported = required_acs <= supported_acs if status == "passed" else bool(required_acs & supported_acs)
                if not supported:
                    gate.add(
                        "BLOCK", "PROTO-REVIEW-VERIFICATION-LEVEL-UNPROVED", review_path,
                        "已提供 ARUN 的结果不足以支撑当前 verification_status",
                        f"{point_ref}: {status}",
                        affected_consumers=("product", "frontend", "backend", "qa", "coding_agent"),
                    )
            continue
        scenarios = [item for item in review_document.get("scenarios", []) or [] if isinstance(item, dict)]
        for step in review_document.get("steps", []) or []:
            if not isinstance(step, dict):
                continue
            status = str(step.get("verification_status", "not_run")).casefold()
            if status not in {"browser_checked", "integration_checked", "accepted", "failed"}:
                continue
            step_id = str(step.get("step_id", "STEP-UNKNOWN"))
            claimed_runs = {
                str(item).upper() for item in step.get("evidence_refs", []) or []
                if str(item).upper().startswith("ARUN-")
            }
            resolved = [acceptance_claims[item] for item in claimed_runs if item in acceptance_claims]
            if not claimed_runs or len(resolved) != len(claimed_runs):
                missing = sorted(claimed_runs - set(acceptance_claims)) or ["ARUN-* missing"]
                gate.add(
                    "BLOCK", "PROTO-REVIEW-VERIFICATION-ARUN-UNRESOLVED", review_path,
                    "验证状态引用的 ARUN 未随本次门禁提供，证据等级不可解析",
                    f"{step_id}: {', '.join(missing)}",
                    affected_consumers=("product", "frontend", "backend", "qa", "coding_agent"),
                )
                continue
            drifted_runs = sorted(
                run_id for run_id in claimed_runs
                if acceptance_claims[run_id]["baseline_version"] != expected_baseline_version
            )
            if drifted_runs:
                gate.add(
                    "BLOCK", "PROTO-REVIEW-VERIFICATION-BASELINE-DRIFT", review_path,
                    "评审步骤引用的 ARUN 不属于当前 review baseline version",
                    f"{step_id}: {', '.join(drifted_runs)}",
                    affected_consumers=("product", "frontend", "backend", "qa", "coding_agent"),
                )
                continue
            qa_packet = ((step.get("role_packets") or {}).get("qa") or {})
            scenario_refs = {str(item).upper() for item in qa_packet.get("scenario_refs", []) or []}
            required_acs = {
                str(item.get("acceptance_ref", "")).upper()
                for item in scenarios
                if (
                    str(item.get("scenario_id", "")).upper() in scenario_refs
                    or step_id in {str(ref).upper() for ref in item.get("covered_step_refs", []) or []}
                )
                and str(item.get("acceptance_ref", "")).upper().startswith("AC-")
            }
            summary = summarize_acceptance_claims(resolved)
            covered_acs = summary["covered_acs"]
            if not required_acs or not required_acs <= covered_acs:
                missing = required_acs - covered_acs
                gate.add(
                    "BLOCK", "PROTO-REVIEW-VERIFICATION-AC-UNPROVED", review_path,
                    "ARUN 没有覆盖当前 STEP 对应的 TEST→AC，不能用无关验收记录升级验证状态",
                    f"{step_id}: {', '.join(sorted(missing or required_acs)) or 'AC-* missing'}",
                    affected_consumers=("product", "frontend", "backend", "qa", "coding_agent"),
                )
                continue
            status_supported_acs = (
                summary["browser_covered_acs"]
                if status == "browser_checked" else
                summary["integration_covered_acs"]
                if status == "integration_checked" else
                summary["accepted_acs"]
                if status == "accepted" else
                summary["failed_acs"]
            )
            level_supported = (
                bool(required_acs & status_supported_acs) if status == "failed"
                else required_acs <= status_supported_acs
            )
            if not level_supported:
                gate.add(
                    "BLOCK", "PROTO-REVIEW-VERIFICATION-LEVEL-UNPROVED", review_path,
                    "已提供 ARUN 的环境或结论不足以支撑当前 verification_status",
                    f"{step_id}: {status}",
                    affected_consumers=("product", "frontend", "backend", "qa", "coding_agent"),
                )
    fallback_baseline = str(gate._frontmatter(gate.read(valid_prd)).get("baseline_version", "")) if valid_prd else ""
    gate.metrics["prototype_browser_evidence"] = check_browser_coverage(gate, acceptance_claims, prototype_level, fallback_baseline)
    gate.metrics["acceptance_run_conclusive"] = conclusive_evidence
    custom_root = args.custom_root
    if custom_root is None and (Path.cwd() / "custom").is_dir():
        custom_root = Path.cwd() / "custom"
    if custom_root is not None:
        artifact_map = {
            "requirement": [args.requirement] if args.requirement and args.requirement.is_file() else [],
            "prd": [args.prd] if args.prd and args.prd.is_file() else [],
            "prototype": valid_prototypes,
            "stage0": [args.inventory] if args.inventory and args.inventory.is_file() else [],
            "handoff": [args.manifest] if args.manifest and args.manifest.is_file() else [],
        }
        gate.check_custom_rules(custom_root, artifact_map, active_domains=tuple(args.domain))


def main() -> int:
    parser = argparse.ArgumentParser(description="Lightweight, non-generative final quality gate")
    parser.add_argument("--profile", choices=["requirement", "prd", "prototype", "handoff", "full", "stage0", "agent_handoff"], required=True)
    parser.add_argument("--requirement", type=Path, help="requirement register YAML")
    parser.add_argument("--register", type=Path, action="append", help="profile=requirement 的侧车需求登记册；提供时执行登记册语义校验")
    parser.add_argument("--review-record", type=Path, help="profile=prd baseline 阶段可选评审记录 YAML；提供时执行签署闭合校验")
    parser.add_argument("--compare-result", nargs=2, type=Path, metavar=("EXPECTED", "OBSERVED"))
    parser.add_argument("--prd", type=Path, help="unified PRD Markdown")
    parser.add_argument("--prototype", type=Path, action="append", help="HTML prototype; repeat for admin/H5/multi-surface handoff")
    parser.add_argument("--prototype-baseline", type=Path, help="Optional previous HTML baseline; inherited prototype blockers become gaps, new regressions still block")
    parser.add_argument("--review-runtime-evidence", type=Path, help="当前 HTML 指纹绑定的实际浏览器评审观察 JSON；不替代业务验收")
    parser.add_argument("--require-review-workspace", action="store_true", help="Require the requested review workspace contract, even when the HTML omits review declarations")
    parser.add_argument("--inventory", type=Path, help="Stage 0 brownfield inventory YAML")
    parser.add_argument("--manifest", type=Path, help="Agent handoff manifest YAML")
    parser.add_argument("--acceptance-run", type=Path, action="append", help="Executed ARUN-* YAML; repeat when prototype AC evidence is split")
    parser.add_argument("--static-report", metavar="SOURCE", help="单份静态阅读稿的用途依据")
    parser.add_argument("--level", choices=["auto", *LEVELS], default="auto")
    parser.add_argument("--stage", choices=list(STAGE_ORDER), default="baseline")
    parser.add_argument("--scope-ref", action="append", default=[], help="Limit stage/P0 evaluation to one stable-ID scope; repeat as needed")
    parser.add_argument("--domain", action="append", default=[], help="当前工件适用的领域 ID；用于隔离 custom 规则，可重复")
    parser.add_argument("--format", choices=["concise", "json"], default="concise")
    parser.add_argument("--language", choices=["auto", "zh-CN", "en-US"], default="auto", help="Human-readable gate diagnostics; auto reads document_language or HTML lang")
    parser.add_argument("--diagnostics", choices=["first", "roots", "summary", "full"], default="roots")
    parser.add_argument("--max-findings", type=int, default=20)
    parser.add_argument("--custom-root", type=Path, help="项目本地私有扩展目录；默认自动发现当前目录 custom/")
    args = parser.parse_args()
    if args.require_review_workspace and args.profile not in {"prototype", "handoff", "full"}:
        parser.error("--require-review-workspace requires a prototype, handoff or full profile")
    if args.static_report is not None and (
        not args.static_report.strip() or args.profile != "prototype" or args.level != "auto"
        or len(args.prototype or []) != 1 or args.prd or args.require_review_workspace
        or args.prototype_baseline or args.acceptance_run or args.review_runtime_evidence or args.manifest
    ):
        parser.error("--static-report requires a source and a single standalone prototype (auto level)")
    explicit_prototype_handoff = args.profile == "prototype" and args.prd is not None
    required = {
        "requirement": ("requirement",),
        "prd": ("prd",),
        "prototype": ("prd", "prototype") if explicit_prototype_handoff else ("prototype",),
        "handoff": ("prd", "prototype"),
        "full": ("requirement", "prd", "prototype"),
        "stage0": ("inventory",),
        "agent_handoff": ("manifest",),
    }[args.profile]
    gate = Gate()
    gate.static_report = args.static_report
    gate.progress = os.environ.get("ADS_GATE_PROGRESS") == "1"
    gate.review_runtime_evidence = args.review_runtime_evidence
    gate.require_review_workspace = args.require_review_workspace
    gate.metrics["review_workspace_required"] = args.require_review_workspace
    # Reject unreadable text inputs before interpreting any business content.
    # Inspect each supplied file so one bad input does not hide another one.
    for name, value in vars(args).items():
        if name == "custom_root":
            continue
        for entry in value if isinstance(value, list) else [value]:
            if isinstance(entry, Path) and entry.is_file():
                try:
                    gate.read(entry)
                except InputReadError:
                    pass
    if not gate._input_errors:
        try:
            if args.compare_result:
                compare_result(gate, *args.compare_result)
            _run_checks(gate, args, required, explicit_prototype_handoff)
        except InputReadError:
            # Nested text dependencies also record their own structured diagnosis.
            # Stop the dependent checks; never continue with invented empty input.
            pass
    path_values = {}
    for value in vars(args).values():
        for entry in value if isinstance(value, list) else [value]:
            if isinstance(entry, Path):
                path_values[str(entry)] = str(entry.resolve())
    retry_command = shell_command([sys.executable, Path(__file__).resolve(), *[path_values.get(arg, arg) for arg in sys.argv[1:]]])
    output_language = resolve_output_language(gate, args.language)
    payload = result_payload(gate, args.profile, retry_command, output_language)
    if args.format == "json":
        # ASCII escaping keeps JSON deterministic even when callers force a legacy
        # console encoding; message_zh remains lossless after JSON decoding.
        print(json.dumps(payload, ensure_ascii=True, indent=2))
    else:
        print(payload["assessment"]["label"])
        summary = payload["summary"]
        print(
            f"{payload['status']} profile={args.profile} blockers={summary['blockers']} "
            f"p0_unknowns={summary['p0_unknowns']} gaps={summary['gaps']}"
        )
        english = output_language.casefold().startswith("en")
        unknowns = gate.metrics.get("unknown_summary")
        if unknowns:
            counts = unknowns["counts"]
            print(("Declared unknowns in scope" if english else "当前范围的已登记未知") +
                  f": open={counts['open']} P0={counts['declared_open_p0']} blocking_now={counts['blocking_now']} " +
                  f"priority_unspecified={counts['open_priority_unspecified']} status_unresolved={counts['status_unresolved']}")
            print("p0_unknowns " + ("above counts legacy finding severity; it is not the count of open P0 decisions." if english else "仅为旧版诊断级别计数，不是未关闭 P0 决定数。"))
        labels = ("Cause", "Fix", "Example") if english else ("原因", "修复", "示例")
        actionable_findings = [item for item in gate.findings if item.severity != "INFO"]
        information_findings = [item for item in gate.findings if item.severity == "INFO"]
        if args.diagnostics == "roots":
            roots, unique_count = diagnostic_roots(actionable_findings, args.max_findings)
            if roots:
                label = "先核对" if output_language.startswith("zh") else "Check first"
                focus = sorted(roots, key=lambda pair: pair[0].severity != "BLOCK")[:3]
                print(label + "  " + " / ".join(
                    f"{item.ref or Path(item.artifact).name} · {localized_finding(item, output_language)['cause']}"
                    for item, _ in focus))
            for item, count in roots:
                ref = f" [{item.ref}]" if item.ref else ""
                localized = localized_finding(item, output_language)
                print(f"{item.severity} {item.code} x{count}{ref}: {localized['message']}")
                print(f"  FILE: {item.artifact}")
                print(f"  {labels[0]}: {localized['cause']}")
                print(f"  {labels[1]}: {localized['how_to_fix']}")
                print(f"  {labels[2]}: {localized['repair_example']}")
            print(
                f"ROOT_GROUPS shown={len(roots)} unique={unique_count} "
                f"repeated_findings_compacted={len(actionable_findings) - len(roots)}"
            )
            print("DETAILS: --format json --diagnostics full (all finding refs; group ref is one example)")
            hidden_groups = unique_count - len(roots)
            if hidden_groups > 0:
                print(f"... {hidden_groups} additional root groups; rerun with --format json")
        else:
            limit = 1 if args.diagnostics == "first" else min(max(args.max_findings, 0), 12) if args.diagnostics == "summary" else max(args.max_findings, 0)
            for item in actionable_findings[:limit]:
                ref = f" [{item.ref}]" if item.ref else ""
                localized = localized_finding(item, output_language)
                print(f"{item.severity} {item.code}{ref}: {localized['message']}")
                print(f"  FILE: {item.artifact}")
                print(f"  {labels[0]}: {localized['cause']}")
                print(f"  {labels[1]}: {localized['how_to_fix']}")
                print(f"  {labels[2]}: {localized['repair_example']}")
            hidden = len(actionable_findings) - limit
            if hidden > 0:
                print(f"... {hidden} additional findings; rerun with --format json")
        for item in information_findings[: min(max(args.max_findings, 0), 5)]:
            localized = localized_finding(item, output_language)
            ref = f" [{item.ref}]" if item.ref else ""
            print(f"INFO {item.code}{ref}: {localized['message']}")
        if len(information_findings) > 5:
            print(f"... {len(information_findings) - 5} additional INFO records; rerun with --format json")
        if actionable_findings:
            print(f"RETRY: {payload['retry_command']}")
        print("NOT_PROVEN: " + ("; " if english else "；").join(payload["not_proven"]))
    return int(payload["exit_code"])


if __name__ == "__main__":
    raise SystemExit(main())
