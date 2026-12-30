#!/usr/bin/env python3
"""Bounded stage-artifact checks; never infer intent or progress from prose."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from cli_support import dependency_message, shell_command, input_error_detail
from scan_requirement_ambiguity import prose_lines

try:
    import yaml
except ModuleNotFoundError as exc:  # pragma: no cover - clean-machine path
    message = dependency_message(getattr(exc, "name", "PyYAML/jsonschema"), "en-US" in sys.argv)
    print(message, file=sys.stderr)
    raise SystemExit(4) from exc

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8")


STAGES = ("frame", "explore", "intake", "clarify", "specify", "review", "baseline", "change", "acceptance")
EARLY_PROFILES = ("frame", "explore", "clarify")
STAGE_INDEX = {name: index for index, name in enumerate(STAGES)}
# Activities prototype/change are recognized but are not automatic lifecycle successors.
GOVERNED_ORDER = ("inventory", "frame", "explore", "intake", "clarify", "specify", "prototype", "review", "baseline", "implementation", "change", "acceptance", "closed")
GOVERNED_INDEX = {name: index for index, name in enumerate(GOVERNED_ORDER)}
def blocking_relation(current: str, stop: str) -> bool | None:
    """True: dependency reached; False: not yet; None: an activity needs explicit scope."""
    if stop == "none":
        return False
    if current not in GOVERNED_INDEX or stop not in GOVERNED_INDEX:
        return None
    if current == stop:
        return True
    if {current, stop} & {"prototype", "change"}:
        return None
    return GOVERNED_INDEX[current] >= GOVERNED_INDEX[stop]


MAX_ARTIFACT_BYTES = 8 * 1024 * 1024
TEXT_ARTIFACT_SUFFIXES = {".md", ".markdown", ".yaml", ".yml", ".json"}
FRONTMATTER_REQUIRED_MESSAGE = (
    "本阶段结构检查需要可读取的 Markdown 元数据或 YAML/JSON 声明，当前输入不满足该检查的输入格式。"
    "这不代表正文无效，也不代表 Word/PDF 无法审查。"
)
FRONTMATTER_REQUIRED_FIX = "保留现有交付格式；若要运行本项结构检查，提供提取后核对过的文本及本阶段必要声明。PRD 正文可用 gate --profile prd 检查，Word/PDF 另核对版式和图片。无需为此重写需求。"
EN_GUIDANCE = {
    "ROUTE-UNKNOWN-ACCEPTANCE-INPUT": ("An explicitly supplied acceptance input has an unrecognized artifact type and stage.", "Identify the intended baseline or mark reference material as supporting."),
    "GATE-NOT-FILE": ("The artifact cannot be read.", "Check the path, UTF-8 encoding, binary content and size."),
    "STAGE-PARSE": ("Artifact declarations could not be parsed.", "Fix brackets, quotes and indentation at the reported location; business content has not been checked. Do not invent business rules to resolve syntax errors."),
    "STAGE-NO-FRONTMATTER": ("This structured stage check needs readable Markdown metadata or YAML/JSON declarations; the input format is unsupported by this check.", "Keep the delivery format. Supply verified extracted text and necessary declarations for this check, or use the PRD gate for prose; inspect Word/PDF layout and images separately. No rewrite is required."),
    "GATE-MISSING-INPUT": ("The selected profile has no artifact.", "Provide the main artifact for this stage."),
    "STAGE-ARTIFACT-TYPE": ("The artifact type does not match this stage.", "Provide the matching existing artifact and declare its actual type/stage; templates are optional starting points."),
    "ROUTE-SCOPE-AMBIGUOUS": ("The inputs contain unrelated project or requirement scopes.", "Route one current scope at a time, or supply the existing explicit relationship connecting these artifacts. Do not create lifecycle files solely for routing."),
    "ROUTE-CYCLE-AMBIGUOUS": ("The current change/baseline cycle cannot be identified from the supplied references.", "Select the current cycle's existing artifacts, or clarify their baseline_version/target_version/change_ref relationship. An older acceptance is not evidence for a new change."),
    "ROUTE-PREREQUISITE": ("The target lacks a prerequisite in the selected scope and baseline cycle.", "Supply the current requirement and relevant review/baseline references. Existing documents may carry these declarations; no separate lifecycle file is required."),
    "STAGE-ANCHOR-MISSING": ("A required ADS semantic anchor is missing.", "Add the named ADS anchor and real content; headings may stay in the document language."),
    "STAGE-BODY-EMPTY": ("No visible stage content was found.", "Check the actual Markdown body. Headings, comments and example blocks alone cannot demonstrate analysis."),
    "STAGE-LOCATION": ("The check could not locate all parts of the analysis.", "Review the existing text. Keep your layout. Optional ADS comments can identify existing passages."),
    "STAGE-SECTION-EMPTY": ("A located section has no visible content.", "Check the cited line and the original text. Correct the locator or supply the missing content."),
    "EXPLORE-OPTIONS-TOO-FEW": ("Fewer than two distinct option bodies were located.", "Compare the proposed change with the cost of keeping the current process, deferring or another real option."),
    "EXPLORE-OPT-OUT-MISSING": ("Could not locate the consequences of keeping or deferring the current approach.", "Review the existing comparison and retain its layout. Keeping the process as it is counts as an option."),
    "EXPLORE-ASSUMPTION-MISSING": ("Could not locate the assumption behind the choice.", "Check the existing reasoning and how to test it. Keep existing references when using a register."),
    "STAGE-PLACEHOLDER": ("The artifact still contains placeholders.", "Replace each placeholder with evidence, an owned assumption or an owned UNK-* item."),
    "CLARIFY-P0-UNKNOWN": ("An open P0 unknown blocks the current stage.", "Close it, narrow scope, or set its real blocks_stage and reversal path."),
    "CLARIFY-P0-NOT-YET-BLOCKING": ("An open P0 unknown has not reached its blocking stage.", "Keep its owner and reversal path, and close it before blocks_stage."),
    "CLARIFY-UNKNOWN-OPEN": ("A non-P0 unknown remains open.", "Keep it owned and close it before its declared blocking stage."),
    "CLARIFY-SCOPE-EMPTY": ("In-scope or out-of-scope content is empty.", "State the real boundary; use an owned UNK-* if the boundary is undecided."),
    "CLARIFY-REQUIREMENT-REF-MISSING": ("The clarification brief is not linked to an intake REQ-*.", "Add requirement_refs in front matter."),
    "ASM-UNTESTED": ("An assumption has not been tested.", "Run the stated validation or keep it as a visible GAP; do not promote it to fact."),
    "ASM-TRACE-MISSING": ("An upstream ASM-* is not dispositioned in clarification.", "Carry, convert to UNK-*, or close it in assumption_refs/assumption_resolutions."),
    "DEC-NO-TRADEOFF": ("A DEC-* record has no option/trade-off evidence.", "Record the selected option, rejected alternative and reversal condition."),
}
ARTIFACT_STAGE = {
    "problem_brief": "frame",
    "solution_sketch": "explore",
    "assumption_register": "explore",
    "requirement_intake": "intake",
    "requirement_register": "intake",
    "requirement_brief": "clarify",
    "discovery_contract": "clarify",
    "decision_record": "clarify",
    "requirement_card": "specify",
    "unified_prd": "specify",
    "unified_requirement_prd": "specify",
    "review_record": "review",
    "baseline": "baseline",
    "change_package": "change",
    "change_request": "change",
    "acceptance_run": "acceptance",
}


@dataclass
class Artifact:
    path: Path
    text: str
    metadata: dict[str, Any]
    kind: str
    stage: str
    confidence: str = "declared"


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


class ArtifactFormatError(ValueError):
    pass


def markdown_frontmatter(text: str) -> dict[str, Any]:
    match = re.match(r"\A---\s*\n(.*?)\n---\s*(?:\n|\Z)", text, re.S)
    if not match:
        if re.match(r"\A---\s*\n", text):
            raise ArtifactFormatError("frontmatter 未闭合 / closing separator missing")
        return {}
    try:
        value = yaml.safe_load(match.group(1)) or {}
    except yaml.YAMLError as exc:
        raise ArtifactFormatError(input_error_detail(exc, 1)) from exc
    if not isinstance(value, dict):
        raise ArtifactFormatError("frontmatter 顶层必须是对象 / mapping required")
    return value


def infer_legacy(path: Path, text: str) -> tuple[str, str]:
    """Bounded compatibility only; this is not natural-language routing."""
    name = path.name.casefold()
    probes = (
        ("acceptance_run", ("arun-", "acceptance-run", "验收执行记录")),
        ("change_package", ("chg-", "change-package", "变更申请")),
        ("review_record", ("review-", "评审记录")),
        ("unified_prd", ("prd", "产品需求文档", "机器可读验收", "工程附录")),
        ("requirement_brief", ("requirement-brief", "需求澄清简报")),
        ("solution_sketch", ("solution-sketch", "方案探索")),
        ("problem_brief", ("problem-brief", "问题简报")),
    )
    # References in a decision/inventory body are not its artifact identity.
    if "decision-record" in name:
        return "decision_record", "supporting"
    if "stage0-inventory" in name:
        return "stage0_inventory", "supporting"
    title = next((line for line in text.splitlines() if re.match(r"^#\s+", line)), "")
    sample = (name + "\n" + title).casefold()
    for kind, markers in probes:
        if any(marker.casefold() in sample for marker in markers):
            return kind, ARTIFACT_STAGE[kind]
    return "unknown", "unknown"


def load_artifact(path: Path) -> Artifact:
    if not path.is_file():
        raise FileNotFoundError(path)
    if path.stat().st_size > MAX_ARTIFACT_BYTES:
        raise ValueError(f"artifact exceeds {MAX_ARTIFACT_BYTES // 1024 // 1024} MiB")
    text = path.read_text(encoding="utf-8-sig")
    if "\x00" in text:
        raise UnicodeError("binary/NUL content is not a text artifact")
    metadata: dict[str, Any] = {}
    if path.suffix.casefold() in {".yaml", ".yml", ".json"}:
        try:
            value = json.loads(text) if path.suffix.casefold() == ".json" else yaml.safe_load(text)
            if not isinstance(value, dict):
                raise ArtifactFormatError("产物顶层必须是对象 / mapping required")
            metadata = value
        except (json.JSONDecodeError, yaml.YAMLError) as exc:
            raise ArtifactFormatError(input_error_detail(exc)) from exc
    else:
        metadata = markdown_frontmatter(text)
    kind = str(metadata.get("artifact", "")).strip().casefold()
    stage = str(metadata.get("stage", "")).strip().casefold()
    if not kind and metadata.get("assumptions") is not None:
        kind = "assumption_register"
    if not kind and metadata.get("review_id"):
        kind = "review_record"
    if not kind and metadata.get("change_id"):
        kind = "change_package"
    if not kind and (metadata.get("run_id") or metadata.get("acceptance_run_id")):
        kind = "acceptance_run"
    if kind and metadata.get("artifact_role") == "supporting":
        return Artifact(path, text, metadata, kind, stage or "supporting", "declared")
    if kind in ARTIFACT_STAGE:
        mapped = ARTIFACT_STAGE[kind]
        if kind in {"requirement_card", "unified_prd", "unified_requirement_prd"} and stage in {"specify", "review", "baseline"}:
            mapped = stage
        return Artifact(path, text, metadata, kind, mapped, "declared")
    if stage in STAGE_INDEX:
        return Artifact(path, text, metadata, kind or "stage_artifact", stage, "declared")
    if kind:
        return Artifact(path, text, metadata, kind, "unknown", "declared")
    kind, stage = infer_legacy(path, text)
    return Artifact(path, text, metadata, kind, stage, "legacy_inferred")


def finding(severity: str, code: str, artifact: Path, message: str, fix: str) -> dict[str, Any]:
    message_en, fix_en = EN_GUIDANCE.get(
        code,
        (f"{code} violates the stage artifact contract.", "Repair the referenced declaration in the existing artifact; a matching template is optional."),
    )
    if code == "STAGE-PARSE":
        message_en += " " + message
    return {
        "severity": severity,
        "code": code,
        "artifact": str(artifact),
        "ref": "",
        "message": message,
        "cause": message,
        "how_to_fix": fix,
        "repair_example": fix,
        "message_zh": message,
        "cause_zh": message,
        "fix_zh": fix,
        "repair_example_zh": fix,
        "message_en": message_en,
        "cause_en": message_en,
        "fix_en": fix_en,
        "repair_example_en": fix_en,
        "affected_consumers": ["product", "delivery"],
        "related_refs": [],
        "binding_source_refs": [],
    }


def localize_findings(findings: list[dict[str, Any]], language: str) -> None:
    if not language.casefold().startswith("en"):
        return
    for item in findings:
        item["message"] = item["message_en"]
        item["cause"] = item["cause_en"]
        item["how_to_fix"] = item["fix_en"]
        item["repair_example"] = item["repair_example_en"]


def anchor_count(text: str, name: str) -> int:
    return len(re.findall(rf"<!--\s*ADS:{re.escape(name)}(?:\s+[^>]*)?\s*-->", text, re.I))


def require_anchors(artifact: Artifact, names: tuple[str, ...], findings: list[dict[str, Any]]) -> None:
    for name in names:
        if not anchor_count(artifact.text, name):
            findings.append(finding(
                "BLOCK", "STAGE-ANCHOR-MISSING", artifact.path,
                f"缺少稳定语义锚点 ADS:{name}",
                f"在现有内容位置补充 <!-- ADS:{name} --> 以供该结构检查定位；标题语言可以自定义，无需新增重复章节。",
            ))


_PLACEHOLDER_BUSINESS_PHRASES = ("资料待补充", "数据待补充", "待补充完整")


def has_placeholder(text: str) -> bool:
    if re.search(
        r"\{[^{}]+\}|(?<![A-Za-z0-9-])(?:TBD|TODO)(?![A-Za-z0-9-])|待确认内容",
        text,
        re.I,
    ):
        return True
    scrubbed = text
    for phrase in _PLACEHOLDER_BUSINESS_PHRASES:
        scrubbed = scrubbed.replace(phrase, "")
    return bool(re.search(r"待补充\s*[:：]|待补充[ \t]*$", scrubbed, re.M))


def anchor_body(text: str, name: str) -> str:
    marker = re.search(rf"<!--\s*ADS:{re.escape(name)}(?:\s+[^>]*)?\s*-->", text, re.I)
    if not marker:
        return ""
    next_marker = re.search(r"<!--\s*ADS:[^>]+-->", text[marker.end():], re.I)
    end = marker.end() + next_marker.start() if next_marker else len(text)
    return text[marker.end():end]


def body_has_content(body: str) -> bool:
    lines = [
        re.sub(r"^[>*\s-]+", "", line).strip()
        for line in body.splitlines()
        if line.strip()
        and not line.lstrip().startswith(("<!--", "#"))
    ]
    payload = "\n".join(line for line in lines if line)
    return bool(payload)  # Placeholder text counts as draft content and is reported separately as GAP.


def _plain_cell(value: str) -> str:
    value = value.strip()
    while (match := re.fullmatch(r"(\*\*|__|`+|\*)(.+)\1", value, re.S)):
        value = match[2].strip()
    return value


def table_cells(line: str) -> list[str]:
    return [_plain_cell(cell) for cell in line.strip().strip("|").split("|")]


def contract_token(value: object) -> str:
    """Accept the templates' translated labels with an explicit machine token."""
    raw = _plain_cell(str(value or "")).casefold()
    match = re.fullmatch(r"[^()（）]*[（(]\s*`?([a-z_]+)`?\s*[）)]", raw)
    token = match[1] if match else raw.strip("`")
    return {"未决": "open", "待关闭": "open", "待确认": "open", "未关闭": "open", "待处理": "open",
            "partial": "open", "in_progress": "open", "部分关闭": "open", "部分解决": "open",
            "已搁置": "open", "搁置": "open", "deferred": "open",
            "已关闭": "closed", "已解决": "resolved", "已取代": "superseded"}.get(token, token)


OPEN_UNKNOWN = {"open", "pending", "blocked"}
CLOSED_UNKNOWN = {"closed", "resolved", "superseded"}


def unknown_rows(text: str) -> list[dict[str, Any]]:
    aliases = {
        "id": {"id", "编号", "unk/rev id", "unk id"}, "priority": {"优先级", "priority"},
        "owner": {"责任人", "负责人", "owner"}, "blocks_stage": {"blocks_stage", "阻断阶段"},
        "affected_refs": {"affected_refs", "scope_refs", "影响范围", "受影响引用"},
        "reversal": {"回退路径", "回退/缩范围路径", "回退/缩范围", "reversal path", "fallback"},
        "status": {"状态", "status", "unk 状态", "unk状态"},
        "resolution_ref": {"resolution_ref", "关闭依据", "解决依据", "决策/证据", "决议/来源", "证据", "resolution", "关闭条件/结论"},
    }
    lines = text.splitlines()
    results: list[dict[str, Any]] = []
    for index in range(len(lines) - 2):
        if not lines[index].lstrip().startswith("|") or not re.match(r"^\s*\|?\s*:?-{3,}", lines[index + 1]):
            continue
        headers = [re.sub(r"\s*/\s*", "/", contract_token(cell)) for cell in table_cells(lines[index])]
        positions = {
            key: next((pos for pos, header in enumerate(headers) if header in names), -1)
            for key, names in aliases.items()
        }
        cursor = index + 2
        while cursor < len(lines) and lines[cursor].lstrip().startswith("|"):
            cells = table_cells(lines[cursor])
            id_position = positions["id"] if positions["id"] >= 0 else 0
            id_cell = cells[id_position] if id_position < len(cells) else ""
            row_id = id_cell.upper() if re.fullmatch(r"UNK-[A-Z0-9-]+", id_cell, re.I) else ""
            if row_id:
                row = {"id": row_id, "line": str(cursor + 1), "_origin": f"body table row {cursor + 1}",
                       "_fields": [key for key, pos in positions.items() if pos >= 0]}
                for key, pos in positions.items():
                    if key != "id" and 0 <= pos < len(cells):
                        row[key] = cells[pos]
                if "affected_refs" in row:
                    # Explicit references only; never infer scope from the issue text.
                    value = str(row["affected_refs"]).strip().strip("`")
                    row["affected_refs"] = [part.strip(" \t`\"'") for part in
                                            re.split(r"[,，;；\s]+", value.strip("[]"))
                                            if part.strip(" \t`\"'") not in {"", "-", "无", "N/A"}]
                # “类型” may mean category, not status. Use it only when the
                # cell actually contains a known unknown-lifecycle token.
                mixed = {"类型", "结论/状态", "状态/结论", "结论·状态", "状态·结论"}
                alternatives = [(pos, contract_token(cells[pos])) for pos, h in enumerate(headers)
                                if h in mixed and pos < len(cells)]
                recognized = [(pos, token) for pos, token in alternatives if token in OPEN_UNKNOWN | CLOSED_UNKNOWN]
                if "status" not in row and recognized:
                    row["status"] = recognized[0][1]
                    row["_fields"].append("status")
                if "resolution_ref" not in row:
                    for pos, token in alternatives:
                        if headers[pos] != "类型" and token not in OPEN_UNKNOWN | CLOSED_UNKNOWN and cells[pos].strip():
                            row["resolution_ref"] = cells[pos]
                            row["_fields"].append("resolution_ref")
                            break
                row["_status_unlocated"] = "status" not in row
                for key in ("status", "blocks_stage"):
                    if key in row:
                        row[key] = contract_token(row[key])
                results.append(row)
            cursor += 1
    if results:
        return results
    for line in lines:
        if "UNK-" not in line or "|" not in line:
            continue
        cells = table_cells(line)
        if len(cells) >= 7 and re.fullmatch(r"UNK-[A-Z0-9-]+", cells[0], re.I):
            results.append({
                "id": cells[0].upper(), "priority": cells[1], "owner": cells[3],
                "blocks_stage": cells[4], "reversal": cells[5], "status": cells[6],
            })
    return results


def is_open(status: str) -> bool:
    return contract_token(status) in OPEN_UNKNOWN


def validate_unknowns(artifact: Artifact, current_stage: str) -> list[dict[str, Any]]:
    findings: list[dict[str, Any]] = []
    for row in unknown_rows(artifact.text):
        status = contract_token(row.get("status", ""))
        if row.get("_status_unlocated"):
            findings.append(finding("GAP", "CLARIFY-UNKNOWN-STATUS-UNLOCATED", artifact.path,
                                    f"{row['id']}: cannot locate status in {row.get('_origin')}", "人工确认该未知项状态；解析不确定不能视为关闭。"))
            continue
        if status not in OPEN_UNKNOWN | CLOSED_UNKNOWN:
            findings.append(finding("BLOCK", "CLARIFY-UNKNOWN-STATUS", artifact.path, f"{row['id']} 未声明有效的未知项状态：{status}", "使用 open/pending/blocked 或 closed/resolved/superseded；未知状态不能视为关闭。"))
            continue
        if not is_open(row.get("status", "")):
            if not row.get("resolution_ref", "").strip() or row["resolution_ref"].strip() in {"-", "无", "待补", "N/A"}:
                findings.append(finding("BLOCK", "CLARIFY-UNKNOWN-CLOSURE", artifact.path, f"{row['id']} 关闭但没有解决依据", "引用已解决该问题的决定或证据；填写 closed 不等于已经解决。"))
            continue
        missing = [key for key in ("owner", "blocks_stage", "reversal") if not row.get(key, "").strip()]
        if missing:
            findings.append(finding(
                "BLOCK", "CLARIFY-UNKNOWN-CONTRACT", artifact.path,
                f"{row['id']} 缺少 {', '.join(missing)}", "补齐责任人、blocks_stage、回退/缩范围路径和状态。",
            ))
            continue
        blocks_stage = contract_token(row["blocks_stage"])
        if blocks_stage not in GOVERNED_INDEX and blocks_stage != "none":
            findings.append(finding("BLOCK", "CLARIFY-UNKNOWN-STAGE", artifact.path, f"{row['id']} 的 blocks_stage 无效：{blocks_stage}", f"使用：{', '.join(GOVERNED_ORDER)}。"))
            continue
        priority = row.get("priority", "P1").strip().upper()
        relation = blocking_relation(current_stage, blocks_stage)
        if relation is None:
            findings.append(finding("GAP", "CLARIFY-UNKNOWN-ACTIVITY-SCOPE", artifact.path, f"{row['id']}: {blocks_stage} 与 {current_stage} 不是可按先后推断的依赖", "保留未知；按本次目标明确它阻断的活动/阶段，不为通过而改业务含义。"))
        elif priority == "P0" and relation:
            findings.append(finding("P0_UNKNOWN", "CLARIFY-P0-UNKNOWN", artifact.path, f"{row['id']} 已阻断 {current_stage}", "由责任人关闭，或记录安全缩范围/回退路径。"))
        elif priority == "P0":
            findings.append(finding("GAP", "CLARIFY-P0-NOT-YET-BLOCKING", artifact.path, f"{row['id']} 必须在 {blocks_stage} 前关闭", "保留责任人和回退路径，并在 blocks_stage 前关闭。"))
        elif relation:
            findings.append(finding("BLOCK", "CLARIFY-UNKNOWN-BLOCKING", artifact.path, f"{row['id']} 已到达阻断阶段 {blocks_stage}", "解决依赖决定或明确缩小交付范围；优先级不能覆盖阻断阶段。"))
        else:
            findings.append(finding("GAP", "CLARIFY-UNKNOWN-OPEN", artifact.path, f"{row['id']} 仍未关闭", "按责任人与 blocks_stage 跟踪关闭，不得静默推断。"))
    return findings


def upstream_assumption_ids(artifact: Artifact) -> set[str]:
    context = artifact.metadata.get("resume_context")
    if not isinstance(context, dict):
        return set()
    root = artifact.path.parent.resolve()
    found: set[str] = set()
    for item in context.get("prior_artifacts", []) or []:
        if not isinstance(item, dict) or str(item.get("stage", "")).casefold() != "explore":
            continue
        candidate = (root / Path(str(item.get("path", "")))).resolve()
        try:
            candidate.relative_to(root)
        except ValueError:
            continue
        if candidate.is_file() and candidate.stat().st_size <= MAX_ARTIFACT_BYTES:
            try:
                found.update(re.findall(r"ASM-[A-Z0-9-]+", candidate.read_text(encoding="utf-8-sig"), re.I))
            except (OSError, UnicodeError):
                continue
    return {item.upper() for item in found}


def validate_assumption_trace(artifact: Artifact) -> list[dict[str, Any]]:
    upstream = upstream_assumption_ids(artifact)
    if not upstream:
        return []
    refs = {str(item).upper() for item in artifact.metadata.get("assumption_refs", []) or []}
    resolutions = artifact.metadata.get("assumption_resolutions", []) or []
    if isinstance(resolutions, list):
        refs.update(
            str(item.get("assumption_ref", "")).upper()
            for item in resolutions if isinstance(item, dict)
        )
    missing = sorted(upstream - refs)
    if not missing:
        return []
    return [finding(
        "GAP", "ASM-TRACE-MISSING", artifact.path,
        f"上游假设未承接、转未知项或关闭：{', '.join(missing)}",
        "在 assumption_refs 或 assumption_resolutions 中逐项登记 carried / converted_to_unknown / closed。",
    )]


def validate_resume(artifact: Artifact) -> list[dict[str, Any]]:
    findings: list[dict[str, Any]] = []
    context = artifact.metadata.get("resume_context")
    if context in (None, {}):
        return findings
    if not isinstance(context, dict):
        return [finding("BLOCK", "STAGE-RESUME-INVALID", artifact.path, "resume_context 必须是对象", "核对现有 resume_context 声明；不使用续跑时可省略，不需要套用固定版本模板。")]
    completed = context.get("completed_stages", [])
    if not isinstance(completed, list) or any(item not in STAGE_INDEX for item in completed):
        findings.append(finding("BLOCK", "STAGE-RESUME-STAGES", artifact.path, "completed_stages 含无效阶段", f"只使用：{', '.join(STAGES)}。"))
    elif any(STAGE_INDEX[left] > STAGE_INDEX[right] for left, right in zip(completed, completed[1:])):
        findings.append(finding("BLOCK", "STAGE-RESUME-ORDER", artifact.path, "completed_stages 顺序倒置", "按九工作站顺序排列已完成阶段。"))
    priors = context.get("prior_artifacts", [])
    if not isinstance(priors, list):
        findings.append(finding("BLOCK", "STAGE-RESUME-INVALID", artifact.path, "prior_artifacts 必须是数组", "每项填写 path、sha256、stage。"))
        return findings
    root = artifact.path.parent.resolve()
    for index, item in enumerate(priors):
        if not isinstance(item, dict) or not {"path", "sha256", "stage"}.issubset(item):
            findings.append(finding("BLOCK", "STAGE-RESUME-INVALID", artifact.path, f"prior_artifacts[{index}] 缺少 path/sha256/stage", "使用模板中的对象结构。"))
            continue
        relative = Path(str(item["path"]))
        candidate = (root / relative).resolve()
        try:
            candidate.relative_to(root)
        except ValueError:
            findings.append(finding("BLOCK", "STAGE-RESUME-PATH-ESCAPE", artifact.path, f"前序产物路径越界：{relative}", "仅引用当前工作目录内的相对路径。"))
            continue
        if not candidate.is_file():
            findings.append(finding("BLOCK", "STAGE-RESUME-MISSING", artifact.path, f"前序产物不存在：{relative}", "恢复文件或移除失效引用并重新评审。"))
            continue
        expected = str(item["sha256"]).casefold()
        if not re.fullmatch(r"[a-f0-9]{64}", expected):
            findings.append(finding("BLOCK", "STAGE-RESUME-HASH-INVALID", artifact.path, f"前序产物哈希格式无效：{relative}", "记录完整 SHA-256。"))
        elif sha256(candidate) != expected:
            findings.append(finding("BLOCK", "STAGE-RESUME-DRIFT", artifact.path, f"前序产物已漂移：{relative}", "确认变更、更新依赖产物后重新计算 SHA-256，不得静默续跑。"))
        if item["stage"] not in STAGE_INDEX:
            findings.append(finding("BLOCK", "STAGE-RESUME-STAGES", artifact.path, f"前序产物阶段无效：{item['stage']}", "使用九工作站之一。"))
    return findings


FRAME_HEADINGS = {
    "problem_owner": r"谁遇到问题、谁对结果负责|受影响者与责任人|问题责任人|problem owner",
    "pain_moment": r"发生在什么时刻|问题场景|痛点|pain moment|pain point",
    "success_signal": r"何谓改善|成功信号|改善目标|success signals?",
    "evidence_hypothesis": r"已知事实、证据与假设|证据与假设|事实与假设|evidence and hypotheses|evidence and assumptions",
    "unknowns": r"未知项与风险|未知项|待核实事项|unknowns(?: and risks)?",
    "next_step": r"下一步|后续行动|next steps?",
}
EXPLORE_HEADINGS = {
    "problem_ref": r"问题与约束|问题背景|问题|problem(?: and constraints)?",
    "options": r"选项比较|方案比较|方案对比|options?|comparison",
    "opt_out": r"(?:OPT-000|维持现状|保留现状|不做|延后|status quo|do nothing|opt[- ]out)(?:[：:、 ].*)?",
    "option": r"(?:OPT-[\w-]+|(?:方案|选项)\s*[一二三四五六七八九十\dA-Z]+|option\s+\w+)(?:[：:、 ].*)?",
    "assumptions": r"可证伪假设|关键假设|假设|assumptions?",
    "recommendation": r"推荐与取舍|推荐方案|推荐|建议|recommendations?(?: and trade.offs)?",
    "next_validation": r"下一验证与停止条件|验证与停止条件|下一步验证|下一步|next validation|validation(?: and stop conditions)?",
}


def early_payload(lines: list[str]) -> str:
    """A marker, a bare reference or a table header cannot stand in for its body."""
    value = "\n".join(lines)
    value = re.sub(r"(?m)^[^|\n]*\|.*\n[ \t|:]*---[ \t|:-]*$", "", value)
    value = re.sub(r"(?m)^[ \t]*#{1,6}[ \t]+.*$|<[^>\n]+>|(?:ASM|OPT|UNK|SRC)-[A-Z0-9*-]+", "", value, flags=re.I)
    value = re.sub(r"(?m)^[^：:\n]{1,32}[:：][ \t]*$", "", value)
    return re.sub(r"[\W_]+", "", value).casefold()


def locate_early(text: str, headings: dict[str, str]) -> dict[str, list[tuple[int, str]]]:
    # Preserve line numbers and inline bodies. NUL cannot occur in a loaded artifact.
    marked = re.sub(r"<!--\s*ADS:([\w-]+)(?:\s+[^>]*)?\s*-->",
                    lambda m: "\0" + m[1].lower() + "\0", text, flags=re.I)
    sections: dict[str, list[tuple[int, str]]] = {}
    name, start, depth, body = "", 0, 0, []

    def finish():
        if name in headings:
            sections.setdefault(name, []).append((start, early_payload(body)))

    for number, line in enumerate(prose_lines(marked), 1):
        for part in re.split(r"(\0[\w-]+\0)", line):
            if not part.strip():
                continue
            if part.startswith("\0"):
                finish()
                name, start, depth, body = part.strip("\0"), number, 0, []
                continue
            title = re.match(r"^\s*(#{1,6})\s+(.+)", part)
            if not title:
                body.append(part)
                continue
            label = re.sub(r"^\d+(?:\.\d+)*[.、)]?\s+", "", title[2].strip(" #*"))
            key = next((key for key, pattern in headings.items() if re.fullmatch(pattern, label, re.I)), "")
            if name and not depth and not body and (not key or key == name):
                depth = len(title[1])  # A marker before a translated heading identifies the same passage.
            elif key or len(title[1]) <= depth or not depth:
                finish()
                name, start, depth, body = key, number, len(title[1]), []
    finish()
    return sections


def gate_analysis(artifact: Artifact, profile: str) -> list[dict[str, Any]]:
    findings: list[dict[str, Any]] = []
    expected = "problem_brief" if profile == "frame" else "solution_sketch"
    stage = str(artifact.metadata.get("stage", profile)).strip().casefold()
    if stage != profile or (artifact.confidence == "declared" and artifact.kind not in {expected, "stage_artifact"}):
        findings.append(finding("BLOCK", "STAGE-ARTIFACT-TYPE", artifact.path,
                                f"{profile} 与产物声明不符，预期 {expected}。", "核对所选文件和阶段，保留现有文档结构。"))
    visible = prose_lines(artifact.text)
    if not early_payload(visible):
        findings.append(finding("BLOCK", "STAGE-BODY-EMPTY", artifact.path,
                                "未找到可读的分析正文。", "核对原文，标题、注释和示例代码本身不能说明分析结果。"))
        return findings + validate_resume(artifact)

    headings = FRAME_HEADINGS if profile == "frame" else EXPLORE_HEADINGS
    sections = locate_early(artifact.text, headings)
    missing = [key for key in headings if key not in sections and key not in {"options", "option", "opt_out", "assumptions"}]
    if missing:
        code = "STAGE-NO-FRONTMATTER" if not sections and not artifact.metadata else "STAGE-LOCATION"
        labels = "、".join(headings[key].split("|")[0] for key in missing)
        issue = finding("GAP", code, artifact.path, f"本阶段结构检查未定位到{labels}，无法据此判断原文是否缺失。",
                        "先在现有正文中人工核对，无需改写或补套模板。也可在对应段前加定位注释，例如 <!-- ADS:" + missing[0] + " -->。")
        issue["message_en"], issue["fix_en"] = EN_GUIDANCE["STAGE-LOCATION"]
        issue["message_en"] += " " + ", ".join(missing)
        issue["cause_en"], issue["repair_example_en"] = issue["message_en"], issue["fix_en"]
        findings.append(issue)
    empty = [f"{key} @line {number}" for key, entries in sections.items() if key != "options" for number, body in entries if not body]
    if empty:
        issue = finding("GAP", "STAGE-SECTION-EMPTY", artifact.path, f"以下位置未读到正文：{', '.join(empty)}。",
                        "核对所列位置，修正定位或补充实际内容。多余的空标记可以删除。")
        issue["cause_en"] = issue["message_en"] = issue["message_en"] + " " + ", ".join(empty)
        findings.append(issue)
    text = "\n".join(visible)
    if profile == "explore" and sections:
        options = {body for _, body in sections.get("option", []) if body}
        opt_out = {body for _, body in sections.get("opt_out", []) if body}
        if not options or len(options | opt_out) < 2:
            findings.append(finding("GAP", "EXPLORE-OPTIONS-TOO-FEW", artifact.path, "未定位到两个有不同正文的可比较选项。",
                                    "先核对已有比较。一项改动和维持现状的代价即可构成比较，无需另造方案。"))
        if "opt_out" not in sections:
            findings.append(finding("GAP", "EXPLORE-OPT-OUT-MISSING", artifact.path, "未定位到维持现状、不做或延后的影响。", "先核对现有选项与取舍，保留原有结构。"))
        if "assumptions" not in sections:
            findings.append(finding("GAP", "EXPLORE-ASSUMPTION-MISSING", artifact.path, "未定位到影响推荐的假设。", "核对已有假设和验证办法，已有假设登记册时沿用其引用。"))
    if profile == "explore" and re.search(r"竞品|competitor", text, re.I) and re.search(r"司法辖区|jurisdiction|文化|culture|本地化|合规适用", text, re.I):
        if not re.search(r"DEC-COMPAT-|UNK-[A-Z0-9-]+", text, re.I):
            findings.append(finding("GAP", "EXPLORE-COMPAT-UNDECIDED", artifact.path, "竞品做法存在地区/文化/合规适用性风险，但未登记决策或未知项", "仅在适用性确有风险时登记 DEC-COMPAT-* 或有责任人的 UNK-*；普通竞品比较无需机械新增。"))
    if has_placeholder(text):
        findings.append(finding("GAP", "STAGE-PLACEHOLDER", artifact.path, "分析仍含占位内容", "用事实、显式假设或未知项替换占位符。"))
    return findings + validate_resume(artifact)


def gate_frame(artifact: Artifact) -> list[dict[str, Any]]:
    return gate_analysis(artifact, "frame")


def gate_explore(artifact: Artifact) -> list[dict[str, Any]]:
    return gate_analysis(artifact, "explore")


def gate_clarify(artifact: Artifact, has_decision_sidecar: bool = False) -> list[dict[str, Any]]:
    findings: list[dict[str, Any]] = []
    if artifact.kind not in {"requirement_brief", "discovery_contract"}:
        findings.append(finding("BLOCK", "STAGE-ARTIFACT-TYPE", artifact.path, "clarify 需要 requirement_brief 或兼容的 discovery_contract", "使用 requirement-brief-template.md；复杂治理项目也可继续使用 Discovery Contract。"))
    if artifact.kind == "requirement_brief":
        names = ["summary", "outcome", "users", "scope_in", "scope_out", "rules", "unknowns", "next_step"]
        if not has_decision_sidecar:
            names.append("decisions")
        require_anchors(artifact, tuple(names), findings)
        refs = artifact.metadata.get("requirement_refs")
        if not isinstance(refs, list) or not any(re.fullmatch(r"REQ-[A-Z0-9-]+", str(item), re.I) for item in refs):
            findings.append(finding("GAP", "CLARIFY-REQUIREMENT-REF-MISSING", artifact.path, "需求澄清简报没有承接 intake 的 REQ-*", "在 front matter 增加 requirement_refs: [REQ-*]。"))
        for name in ("scope_in", "scope_out"):
            body = anchor_body(artifact.text, name)
            if anchor_count(artifact.text, name) and not body_has_content(body):
                findings.append(finding("BLOCK", "CLARIFY-SCOPE-EMPTY", artifact.path, f"ADS:{name} 没有真实边界内容", "写明纳入/不做边界；未决定时转成有责任人的 UNK-*。"))
        decision_body = anchor_body(artifact.text, "decisions")
        if "DEC-" in decision_body and not re.search(r"取舍|未采用|未选|而非|trade[ -]?off|alternative|option", decision_body, re.I):
            findings.append(finding("GAP", "DEC-NO-TRADEOFF", artifact.path, "DEC-* 只有结论，没有选项与取舍", "补充已选方案、未选方案及反转条件。"))
    rows = unknown_rows(artifact.text)
    if "UNK-" in artifact.text and not rows:
        findings.append(finding("BLOCK", "CLARIFY-UNKNOWN-UNSTRUCTURED", artifact.path, "未知项未形成可解析的结构化记录", "使用模板表格登记 ID、优先级、责任人、blocks_stage、回退路径和状态。"))
    findings.extend(validate_unknowns(artifact, "clarify"))
    if has_placeholder(artifact.text):
        findings.append(finding("GAP", "STAGE-PLACEHOLDER", artifact.path, "需求简报仍含占位内容", "未确定内容必须转成有责任人的 UNK-*，不得保留无主占位符。"))
    findings.extend(validate_assumption_trace(artifact))
    return findings + validate_resume(artifact)

def validate_decision_sidecar(sidecar: Artifact, brief: Artifact) -> list[dict[str, Any]]:
    findings: list[dict[str, Any]] = []
    # A concise decision table is a current supported record. Legacy ADS
    # markers remain readable but do not mandate five new sections.
    decision_ids = set(re.findall(r"DEC-[A-Z0-9-]+", sidecar.text, re.I))
    if not decision_ids:
        findings.append(finding("BLOCK", "DEC-RECORD-EMPTY", sidecar.path, "决策侧车没有 DEC-*", "至少记录决策、选项与取舍、依据和决策人。"))
    brief_refs = set(re.findall(r"DEC-[A-Z0-9-]+", brief.text, re.I))
    missing = sorted(item.upper() for item in brief_refs - decision_ids)
    if missing:
        findings.append(finding("BLOCK", "DEC-RECORD-UNBOUND", sidecar.path, f"需求简报引用了未登记决策：{', '.join(missing)}", "补入决策侧车，或移除无效引用。"))
    if not re.search(r"决策人|有权决定者|decision owner|authorized decision maker", sidecar.text, re.I):
        findings.append(finding("BLOCK", "DEC-OWNER-MISSING", sidecar.path, "决策记录缺少决策人字段", "为每个 DEC-* 记录有权责任人。"))
    if decision_ids and not re.search(r"取舍|未采用|未选|而非|trade[ -]?off|alternative|option", sidecar.text, re.I):
        findings.append(finding("GAP", "DEC-NO-TRADEOFF", sidecar.path, "决策记录没有可审计的选项与取舍", "补充已选方案、被拒方案、拒绝原因和反转条件。"))
    if "UNK-" in sidecar.text and not unknown_rows(sidecar.text) and not re.search(r"UNK-[A-Z0-9-]+[^\n]*(?:closed|已关闭)", sidecar.text, re.I):
        findings.append(finding("BLOCK", "CLARIFY-UNKNOWN-UNSTRUCTURED", sidecar.path, "决策侧车中的开放未知项不可解析", "使用标准未知项表格登记完整合同。"))
    findings.extend(validate_unknowns(sidecar, "clarify"))
    if has_placeholder(sidecar.text):
        findings.append(finding("GAP", "STAGE-PLACEHOLDER", sidecar.path, "决策记录仍含占位内容", "用已确认决策或有责任人的 UNK-* 替换。"))
    return findings + validate_resume(sidecar)

def validate_assumption_sidecar(sidecar: Artifact, solution: Artifact) -> list[dict[str, Any]]:
    findings: list[dict[str, Any]] = []
    rows = sidecar.metadata.get("assumptions")
    if not isinstance(rows, list) or not rows:
        return [finding("BLOCK", "ASM-REGISTER-EMPTY", sidecar.path, "假设寄存器没有 assumptions", "至少登记一个可证伪 ASM-*。")]
    required = {"id", "statement", "category", "validation_method", "success_threshold", "failure_action", "owner", "status"}
    ids: list[str] = []
    for index, row in enumerate(rows):
        if not isinstance(row, dict) or not required.issubset(row):
            findings.append(finding("BLOCK", "ASM-REGISTER-ROW", sidecar.path, f"assumptions[{index}] 字段不完整", "使用 assumption-register-template.yaml 补齐验证阈值、失败动作、责任人和状态。"))
            continue
        row_id = str(row["id"]).upper()
        ids.append(row_id)
        if not re.fullmatch(r"ASM-[A-Z0-9-]+", row_id):
            findings.append(finding("BLOCK", "ASM-ID-INVALID", sidecar.path, f"假设 ID 无效：{row['id']}", "使用 ASM-* 稳定 ID。"))
        if str(row.get("status", "")).casefold() == "untested":
            findings.append(finding("GAP", "ASM-UNTESTED", sidecar.path, f"{row_id} 尚未验证", "执行 validation_method，或保留 GAP，禁止把假设晋升为事实。"))
        if has_placeholder(yaml.safe_dump(row, allow_unicode=True)):
            findings.append(finding("GAP", "STAGE-PLACEHOLDER", sidecar.path, f"{row_id} 仍含占位内容", "填入可证伪陈述、阈值、责任人和失败动作。"))
    if len(ids) != len(set(ids)):
        findings.append(finding("BLOCK", "ASM-ID-DUPLICATE", sidecar.path, "假设寄存器存在重复 ID", "为每个假设保留唯一 ASM-*。"))
    solution_refs = {item.upper() for item in re.findall(r"ASM-[A-Z0-9-]+", "\n".join(prose_lines(solution.text)), re.I)}
    if not solution_refs:
        findings.append(finding("GAP", "EXPLORE-ASSUMPTION-MISSING", solution.path,
                                "已提供假设登记册，但未定位到方案正文中的 ASM-* 引用。",
                                "核对哪些现有假设影响方案，引用对应编号。若无关联，移除本次检查中多传的登记册。"))
    missing = sorted(solution_refs - set(ids))
    if missing:
        findings.append(finding("BLOCK", "ASM-REGISTER-UNBOUND", sidecar.path, f"方案草图引用了未登记假设：{', '.join(missing)}", "补入寄存器，或移除无效引用。"))
    return findings + validate_resume(sidecar)

def retry_command(profile, language, paths):
    return shell_command([sys.executable, Path(__file__).with_name("ai_delivery_spec_cli.py"), "gate", "--profile", profile, "--language", language,
                          *[token for path in paths for token in ("--artifact", path.resolve())]])


def result(profile: str, findings: list[dict[str, Any]], artifacts: list[Artifact], language: str = "zh-CN") -> tuple[int, dict[str, Any]]:
    localize_findings(findings, language)
    english = language.casefold().startswith("en")
    blocks = sum(item["severity"] == "BLOCK" for item in findings)
    p0 = sum(item["severity"] == "P0_UNKNOWN" for item in findings)
    gaps = sum(item["severity"] == "GAP" for item in findings)
    code = 2 if blocks else 3 if p0 else 1 if gaps else 0
    statuses = {0: "PASS", 1: "REVIEW_COMPLETE_WITH_GAPS", 2: "BLOCKED", 3: "BLOCKED_BY_P0_UNKNOWN"}
    return code, {
        "status": statuses[code],
        "profile": profile,
        "output_language": "en-US" if english else "zh-CN",
        "summary": {"blockers": blocks, "p0_unknowns": p0, "gaps": gaps, "findings": len(findings)},
        "coverage": ("Stage structure, located content and checkpoint hashes. Business correctness and approval require separate review." if english else "检查阶段产物结构、可定位的正文和断点哈希。业务正确性和批准情况仍需另行核实。"),
        "not_proven": (["customer/domain correctness", "solution value", "implementation/runtime behavior", "real acceptance"] if english else ["客户/领域正确性", "方案价值", "实现与运行时行为", "真实验收"]),
        "retry_command": retry_command(profile, "en-US" if english else "zh-CN", [item.path for item in artifacts]),
        "metrics": {"artifact_count": len(artifacts), "artifact_kinds": [item.kind for item in artifacts]},
        "findings": findings,
    }


def diagnostic_roots(findings: list[dict[str, Any]], limit: int) -> tuple[list[tuple[dict[str, Any], int]], int]:
    """Compact repeated findings by stable root-cause code, preserving first-seen order."""
    first: dict[tuple[str, str, str], dict[str, Any]] = {}
    counts: dict[tuple[str, str, str], int] = {}
    order: list[tuple[str, str, str]] = []
    for item in findings:
        unknown = re.search(r"\bUNK-[A-Z0-9-]+", str(item.get("message", "")), re.I) if "UNKNOWN" in item["code"] else None
        code = (str(item["code"]), str(item.get("artifact", "")), unknown[0] if unknown else "")
        if code not in first:
            first[code] = item
            order.append(code)
        counts[code] = counts.get(code, 0) + 1
    selected = order[:max(limit, 0)]
    return [(first[code], counts[code]) for code in selected], len(order)


def run_gate(args: argparse.Namespace) -> int:
    findings: list[dict[str, Any]] = []
    artifacts: list[Artifact] = []
    for path in args.artifact:
        if path.is_file() and path.suffix.casefold() not in TEXT_ARTIFACT_SUFFIXES:
            findings.append(finding("BLOCK", "STAGE-NO-FRONTMATTER", path, FRONTMATTER_REQUIRED_MESSAGE, FRONTMATTER_REQUIRED_FIX))
            continue
        try:
            artifacts.append(load_artifact(path))
        except ArtifactFormatError as exc:
            findings.append(finding("BLOCK", "STAGE-PARSE", path, str(exc), "修复所示行列的格式；尚未检查业务，不补写业务规则来消除语法错误。"))
        except (OSError, UnicodeError, ValueError) as exc:
            findings.append(finding("BLOCK", "GATE-NOT-FILE", path, f"无法读取产物：{exc}", "检查路径、UTF-8 编码、二进制内容和文件大小。"))
    if not artifacts:
        if not findings:
            findings.append(finding("BLOCK", "GATE-MISSING-INPUT", Path("<artifact>"), f"profile={args.profile} 至少需要一个 --artifact", "提供该阶段的主产物。"))
    else:
        candidates = [item for item in artifacts if item.kind not in {"assumption_register", "decision_record"}]
        primary = next((item for item in candidates if item.stage == args.profile), (candidates or artifacts)[0])
        if args.profile == "clarify" and primary.path.suffix.casefold() in {".md", ".markdown"} and not primary.metadata:
            findings.append(finding("BLOCK", "STAGE-NO-FRONTMATTER", primary.path, FRONTMATTER_REQUIRED_MESSAGE, FRONTMATTER_REQUIRED_FIX))
        elif args.profile == "frame":
            findings.extend(gate_frame(primary))
        elif args.profile == "explore":
            findings.extend(gate_explore(primary))
            sidecars = [item for item in artifacts if item.kind == "assumption_register"]
            for sidecar in sidecars:
                findings.extend(validate_assumption_sidecar(sidecar, primary))
        else:
            decision_sidecars = [item for item in artifacts if item.kind == "decision_record"]
            findings.extend(gate_clarify(primary, bool(decision_sidecars)))
            for sidecar in decision_sidecars:
                findings.extend(validate_decision_sidecar(sidecar, primary))
        for item in artifacts:
            if item is not primary and not (
                (args.profile == "explore" and item.kind == "assumption_register")
                or (args.profile == "clarify" and item.kind == "decision_record")
            ):
                findings.extend(validate_resume(item))
    language = args.language
    if language == "auto":
        language = str(primary.metadata.get("document_language", "zh-CN")) if artifacts else "zh-CN"
    code, payload = result(args.profile, findings, artifacts, language)
    invalid = any(f["code"] == "STAGE-PARSE" for f in findings)
    payload["exit_code"] = code
    payload["assessment"] = {"kind": "input_error" if invalid else "static_check",
                             "label": ("Stage check only" if language.casefold().startswith("en") else "仅检查阶段材料")}
    payload["retry_command"] = retry_command(args.profile, payload["output_language"], args.artifact)
    english = language.casefold().startswith("en")
    if args.format == "json":
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        summary = payload["summary"]
        print(f"{payload['status']} profile={args.profile} blockers={summary['blockers']} p0_unknowns={summary['p0_unknowns']} gaps={summary['gaps']}")
        fix_label = "Fix" if english else "修复"
        if args.diagnostics == "roots":
            roots, unique_count = diagnostic_roots(findings, args.max_findings)
            for item, count in roots:
                print(f"{item['severity']} {item['code']} x{count}: {item['message']}\n  FILE: {item['artifact']}\n  {fix_label}: {item['how_to_fix']}")
            print(
                f"ROOT_GROUPS shown={len(roots)} unique={unique_count} "
                f"repeated_findings_compacted={len(findings) - len(roots)}"
            )
            hidden_groups = unique_count - len(roots)
            if hidden_groups > 0:
                print(f"... {hidden_groups} additional root groups; rerun with --format json")
        else:
            limit = 1 if args.diagnostics == "first" else 12 if args.diagnostics == "summary" else args.max_findings
            for item in findings[:max(limit, 0)]:
                print(f"{item['severity']} {item['code']}: {item['message']}\n  FILE: {item['artifact']}\n  {fix_label}: {item['how_to_fix']}")
        if findings:
            print("RETRY: " + payload["retry_command"])
        print("NOT_PROVEN: " + ("; " if english else "；").join(payload["not_proven"]))
    return code


def route_cycle(artifacts: list[Artifact], findings: list[dict[str, Any]]) -> tuple[list[Artifact], Artifact | None]:
    """Select a declared cycle, never order arbitrary version labels or mtimes.

    The supplied documents remain the source: references can live in an existing
    PRD/change record. Supporting material cannot by itself advance a lifecycle.
    """
    known = [item for item in artifacts if item.stage in STAGE_INDEX
             and item.metadata.get("artifact_role") != "supporting"]
    if not known:
        return [], None

    def scalar(item: Artifact, key: str) -> str:
        value = item.metadata.get(key)
        return str(value).strip() if isinstance(value, (str, int, float)) else ""

    def refs(item: Artifact) -> set[str]:
        result: set[str] = set()
        for key in ("requirement_refs", "scope_refs", "affected_refs"):
            value = item.metadata.get(key, [])
            if isinstance(value, list):
                result.update(v for v in value if isinstance(v, str) and v)
        return result

    projects = {scalar(item, "project_id") for item in known} - {""}
    scopes = [refs(item) for item in known if refs(item)]
    if len(projects) > 1 or (scopes and not set.intersection(*scopes)):
        findings.append(finding(
            "BLOCK", "ROUTE-SCOPE-AMBIGUOUS", Path("<route>"),
            "输入包含不同项目或无共同需求范围，不能合并推断当前进度。",
            "一次只传入本轮范围的已有产物；如确属同一变更，在现有记录中标明其 requirement_refs/scope_refs 关系。不要求新建生命周期文件。",
        ))
        return known, None

    changes = [item for item in known if item.stage == "change" and
               scalar(item, "status") not in {"closed", "rejected", "cancelled", "superseded"}]
    versions = {scalar(item, "baseline_version") for item in known} - {""}

    def ambiguous(message: str):
        findings.append(finding(
            "BLOCK", "ROUTE-CYCLE-AMBIGUOUS", Path("<route>"), message,
            "只传入当前基线/变更链的已有产物，或核对已有 baseline_version、target_version、change_ref 引用。旧验收不能代替本轮评审；不要求额外台账。",
        ))

    if len(changes) > 1:
        ambiguous("输入含多条未结束变更，无法确定本轮处理哪条变更。")
        return known, None
    if not changes:
        candidates = [item for item in known if item.stage != "change"]
        if len(versions) > 1:
            ambiguous("输入含多个基线版本，没有声明本轮变更关系；不能按阶段序号选择旧验收。")
            return candidates, None
        return candidates, max(candidates, key=lambda item: STAGE_INDEX[item.stage]) if candidates else None

    change = changes[0]
    source, target = scalar(change, "baseline_version"), scalar(change, "target_version")
    change_id = scalar(change, "change_id")

    def linked(item: Artifact) -> bool:
        many = item.metadata.get("change_refs", [])
        return bool(change_id and (scalar(item, "change_ref") == change_id or
                    isinstance(many, list) and change_id in many))

    selected = [change]
    for item in known:
        if item is change or item.stage == "change":
            continue
        version = scalar(item, "baseline_version")
        if linked(item) or (target and version == target):
            selected.append(item)
        elif version and version == source:
            # An accepted source baseline is useful history, not new-cycle proof.
            continue
        elif not version and not source and not target and item.stage != "acceptance":
            # Existing unversioned, single-cycle inputs remain supported.
            selected.append(item)
        else:
            ambiguous(f"无法确认 {item.path.name} 属于当前变更 {change_id or change.path.name} 的哪一轮；其阶段不计入本轮前置证明。")
    reached = [item for item in selected if item.stage in {"baseline", "acceptance"}]
    current = max(reached, key=lambda item: STAGE_INDEX[item.stage]) if reached else change
    return selected, current


def run_route(args: argparse.Namespace) -> int:
    artifacts: list[Artifact] = []
    findings: list[dict[str, Any]] = []
    for path in args.artifact:
        try:
            item = load_artifact(path)
            artifacts.append(item)
            findings.extend(validate_resume(item))
        except (OSError, UnicodeError, ValueError) as exc:
            findings.append(finding("BLOCK", "ROUTE-ARTIFACT-READ", path, f"无法读取已有产物：{exc}", "检查路径、UTF-8 编码、二进制内容和文件大小。"))
    target = args.target
    if target == "acceptance":
        for item in artifacts:
            if item.metadata.get("artifact") and item.stage == "unknown" and item.metadata.get("artifact_role") != "supporting":
                findings.append(finding("BLOCK", "ROUTE-UNKNOWN-ACCEPTANCE-INPUT", item.path,
                                        f"未识别参与本次验收比对的产物类型：{item.kind}。",
                                        "核对本次规格的类型或阶段；仅供参考的资料可声明为 supporting。"))
    known, current = route_cycle(artifacts, findings)
    stages_present = {item.stage for item in known}
    already_reached = bool(
        current
        and STAGE_INDEX[current.stage] >= STAGE_INDEX[target]
        and (current.stage != "change" or target == "change")
    )
    missing: set[str] = set()
    if not already_reached:
        if target == "review" and "specify" not in stages_present:
            missing = {"specify"}
        elif target == "baseline":
            missing = {"specify", "review"} - stages_present
        elif target in {"change", "acceptance"} and "baseline" not in stages_present:
            missing = {"baseline"}
    if missing:
        findings.append(finding(
            "BLOCK", "ROUTE-PREREQUISITE", Path("<route>"),
            f"{target} 缺少前置产物：{', '.join(sorted(missing))}",
            "提供当前统一 PRD/需求卡及相应评审/基线引用；不要凭空进入下游阶段。",
        ))
    if current and target == "acceptance" and current.stage == "baseline":
        path = ["baseline", "acceptance"]
        entry = "baseline"
    elif current and target == "acceptance" and current.stage == "change":
        path = ["change", "baseline", "acceptance"]
        entry = "change"
    elif current and target == "baseline" and current.stage == "change":
        path = ["change", "baseline"]
        entry = "change"
    elif current and STAGE_INDEX[current.stage] < STAGE_INDEX[target]:
        path = list(STAGES[STAGE_INDEX[current.stage]: STAGE_INDEX[target] + 1])
        entry = current.stage
    else:
        path = [target]
        entry = target
    blocks = sum(item["severity"] == "BLOCK" for item in findings)
    payload = {
        "status": "BLOCKED" if blocks else "PASS",
        "target_stage": target,
        "recommended_entry_stage": entry,
        "assessment": {"kind": "route_check", "label": "本次仅检查阶段入口及其声明。"},
        "not_proven": ["业务授权", "实际执行", "业务签收"],
        "path": path,
        "current_artifact_stage": current.stage if current else None,
        "artifacts": [{"path": str(item.path), "artifact": item.kind, "stage": item.stage, "confidence": item.confidence,
                       "selected_cycle": item in known, "applicable_stages": item.metadata.get("applicable_stages", [])} for item in artifacts],
        "findings": findings,
        "rule": "显式 target_stage 由用户/Agent 的语义判断提供；本工具不读取自然语言关键词，也不覆盖否定约束。",
    }
    if args.format == "json":
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        print(f"{payload['status']} target={target} entry={entry} path={' -> '.join(path)}")
        print(payload["assessment"]["label"])
        for item in findings:
            print(f"{item['severity']} {item['code']}: {item['message_zh']}")
    return 2 if blocks else 0


def main() -> int:
    parser = argparse.ArgumentParser(description="AI Delivery Spec stage contract helper")
    sub = parser.add_subparsers(dest="command", required=True)
    gate = sub.add_parser("gate")
    gate.add_argument("--profile", choices=EARLY_PROFILES, required=True)
    gate.add_argument("--artifact", type=Path, action="append", default=[])
    gate.add_argument("--format", choices=("concise", "json"), default="concise")
    gate.add_argument("--language", choices=("auto", "zh-CN", "en-US"), default="auto")
    gate.add_argument("--diagnostics", choices=("first", "roots", "summary", "full"), default="roots")
    gate.add_argument("--max-findings", type=int, default=20)
    gate.set_defaults(func=run_gate)
    route = sub.add_parser("route")
    route.add_argument("--target", choices=STAGES, required=True)
    route.add_argument("--artifact", type=Path, action="append", default=[])
    route.add_argument("--format", choices=("concise", "json"), default="concise")
    route.set_defaults(func=run_route)
    args = parser.parse_args()
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
