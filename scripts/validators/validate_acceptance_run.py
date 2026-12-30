#!/usr/bin/env python3
"""Validate executable acceptance results, evidence and sign-off semantics."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from collections.abc import Callable
from pathlib import Path
from urllib.parse import unquote, urlsplit

import yaml
from jsonschema import Draft202012Validator, FormatChecker


if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8")


ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
from cli_support import input_error_detail, read_utf8_input
from change_package_contract import meaningful
from stage_contract import markdown_frontmatter
from validators.validate_prd_semantics import PrdIds, collect_prd_ids
SCHEMA = ROOT / "schemas" / "acceptance-run.schema.json"


def local_evidence_path(document_path: Path, uri: str) -> tuple[Path | None, str | None]:
    """Resolve a local evidence URI without allowing it to escape the ARUN directory."""
    if not meaningful(uri):
        return None, "证据引用为空或仍是占位，请填写实际回执。"
    try:
        parsed = urlsplit(uri)
    except ValueError as exc:
        return None, f"无效的证据引用：{uri} ({exc})"
    if parsed.scheme in {"http", "https"} and parsed.netloc:
        return None, None
    if parsed.scheme or parsed.netloc:
        return None, f"不支持的证据 URI：{uri}；仅允许相对路径或 http(s) URL"
    relative = Path(unquote(parsed.path))
    if relative.anchor or ":" in str(relative) or "\0" in str(relative):
        return None, f"本地证据必须使用 ARUN 目录内的相对路径：{uri}"
    try:
        root = document_path.parent.resolve()
        candidate = (root / relative).resolve()
        candidate.relative_to(root)
    except (OSError, ValueError, RuntimeError):
        return None, f"本地证据路径越过 ARUN 目录：{uri}"
    if not candidate.is_file():
        return None, f"本地证据文件不存在：{uri}"
    return candidate, None


def validate_evidence_refs(document: dict, document_path: Path, *, verify_local: bool = False) -> list[str]:
    """Validate direct paths/URLs and EVD-* references declared by one ARUN."""
    failures: list[str] = []
    catalog: dict[str, dict] = {}
    for entry in document.get("evidence_catalog", []) or []:
        if not isinstance(entry, dict):
            continue
        evidence_id = str(entry.get("id", ""))
        if evidence_id in catalog:
            failures.append(f"evidence_catalog 存在重复 ID：{evidence_id}")
        elif evidence_id:
            catalog[evidence_id] = entry

    def resolve(ref: str, owner: str) -> bool:
        uri = ref
        expected_hash = ""
        if ref.startswith("EVD-"):
            entry = catalog.get(ref)
            if not entry:
                failures.append(f"{owner} 引用的 {ref} 未在 evidence_catalog 中登记")
                return False
            uri = str(entry.get("uri", ""))
            expected_hash = str(entry.get("sha256", ""))
        local_path, error = local_evidence_path(document_path, uri)
        if error:
            failures.append(f"{owner}：{error}")
            return False
        if local_path is not None:
            if verify_local and not readable_receipt(document_path, local_path):
                failures.append(f"{owner} 的本地回执为空、不可读或指回记录自身：{ref}")
                return False
            if expected_hash:
                digest = hashlib.sha256()
                try:
                    with local_path.open("rb") as stream:
                        for chunk in iter(lambda: stream.read(65536), b""):
                            digest.update(chunk)
                except OSError:
                    failures.append(f"{owner} 的证据无法读取：{ref}")
                    return False
                if digest.hexdigest() != expected_hash:
                    failures.append(f"{owner} 的证据哈希不一致：{ref}")
                    return False
        return local_path is not None

    accepted = document.get("conclusion") in {"accepted", "accepted_with_conditions"}
    for item in document.get("items", []) or []:
        if not isinstance(item, dict):
            continue
        item_id = str(item.get("id", "<unknown>"))
        refs = item.get("evidence_refs", []) or []
        if item.get("result") == "pass" and not refs:
            failures.append(f"{item_id} 结果为 pass，但没有证据引用")
        local_refs = [resolve(str(ref), item_id) for ref in refs]
        if verify_local and (item.get("mandatory") or accepted) and item.get("result") == "pass" and not any(local_refs):
            failures.append(f"{item_id} 的通过结论缺少可在本次读取的证据；可引用本地结果或已保存的外部执行回执。")
    for sign_off in document.get("sign_offs", []) or []:
        if not isinstance(sign_off, dict) or not sign_off.get("evidence_ref"):
            continue
        owner = f"签署人 {sign_off.get('actor', '<unknown>')}"
        local = resolve(str(sign_off["evidence_ref"]), owner)
        if verify_local and accepted and not local:
            failures.append(f"{owner} 的接受结论缺少可读取的本地签认回执。")
    return failures


def _small_text(path: Path) -> str | None:
    if path.suffix.casefold() not in {".txt", ".md", ".log"}:
        return None
    try:
        with path.open("rb") as stream:
            data = stream.read(65537)
        return data.decode("utf-8-sig") if len(data) <= 65536 else None
    except (OSError, UnicodeError):
        return None


def readable_receipt(record: Path, path: Path) -> bool:
    try:
        if path.samefile(record):
            return False
        text = _small_text(path)
        if text is not None:
            return meaningful(text)
        with path.open("rb") as stream:
            return bool(stream.read(1))
    except OSError:
        return False


def _labels(text: str) -> dict[str, str]:
    """Only unambiguous label + numeric ID pairs. Differences are review hints."""
    values = {}
    for key, value in re.findall(r"(?<!\w)([^\W\d_]{1,20})[ \t:：#]+([0-9]{1,32})(?![0-9.\-])", text):
        values.setdefault(key, set()).add(value)
    return {key: next(iter(ids)) for key, ids in values.items() if len(ids) == 1}


def receipt_scope(doc: dict, path: Path) -> list[dict]:
    """Point reviewers to the original receipt. A digest never proves its business meaning."""
    catalog = {e["id"]: e["uri"] for e in doc.get("evidence_catalog", [])}
    rows, labels = [], {}
    for item in doc["items"]:
        if not item["evidence_refs"]:
            continue
        row = dict(item=item["id"], acceptance_ref=item["acceptance_ref"],
                   requirement_refs=item["requirement_refs"], evidence_refs=[])
        expected = _labels(item["actual_result"])
        for ref in item["evidence_refs"]:
            uri = catalog.get(ref, ref)
            local, _ = local_evidence_path(path, uri)
            # Never expose URL query strings, receipt contents or observed IDs in reports.
            display = ref if ref in catalog else (ref.partition("?")[0] if local else "(remote)")
            row["evidence_refs"].append(display)
            if local and expected:
                if local not in labels:
                    labels[local] = _labels(_small_text(local) or "")
                actual = labels[local]
                differences = sorted(k for k in expected.keys() & actual.keys() if expected[k] != actual[k])
                if differences:
                    row.setdefault("identifier_conflicts", {})[display] = differences
        rows.append(row)
    return rows


def execution_denied(environment: str, kind: str) -> bool:
    """Bounded explicit execution denial, not every occurrence of no/not."""
    english = {
        "browser": r"(?:browser|chrome|chromium|edge|firefox|safari|webkit|playwright)",
        "integration": r"(?:integration|sit|uat|staging)",
    }.get(kind)
    chinese = {"browser": r"(?:浏览器|Chrome|Playwright)", "integration": r"(?:联调|集成|预发布)"}.get(kind)
    if not english:
        return False
    text = environment.casefold()
    for clause in re.split(r"[;；。\n]", text):
        # Match the named execution environment, not unrelated settings like 'no extensions'.
        if re.search(r"\b(?:(?:no|without)\s+(?:real\s+)?|not\s+(?:a\s+)?)" + english + r"\b(?:\s+(?:tests?|testing|execution|run))?(?=\s*[,.)]|\s*$)", clause):
            return True
        if re.search(r"\b" + english + r"\b\s*(?:(?:tests?|testing|execution)\s*)?(?:(?:was|is|were|are)\s*)?[(:,\-]?\s*(?:unavailable|unexecuted|not\s+(?:executed|run|performed|available))\b", clause):
            return True
        if re.search(r"\b(?:unavailable|unexecuted)\s+" + english + r"\b", clause):
            return True
        if re.search(r"未(?:进行|执行)?(?:真实)?\s*" + chinese + "|" + chinese + r"(?:测试|执行)?\s*(?:未执行|未运行|不可用)", clause, re.I):
            return True
    return False


def execution_environment(doc: dict) -> tuple[bool, bool]:
    """Classify declarations, never infer execution from a keyword mention."""
    kind = doc.get("execution_type")
    environment = str(doc.get("environment", "")).strip().casefold()
    if kind is not None:
        return (kind == "browser" and not execution_denied(environment, "browser"),
                kind == "integration" and not execution_denied(environment, "integration"))
    # Legacy free text is accepted only as an affirmative environment label.
    if re.search(r"^(?:no|not|without|unavailable|missing|unexecuted)\b|^(?:未|没有|仅|无法|不支持)", environment):
        return False, False
    browser = bool(re.match(r"(?:browser\b|chrome\b|chromium\b|edge\b|firefox\b|safari\b|webkit\b|playwright\b|真实浏览器|浏览器)", environment))
    integration = bool(re.match(r"(?:integration\b|sit\b|uat\b|staging\b|集成|联调|预发布)", environment))
    return browser and not execution_denied(environment, "browser"), integration and not execution_denied(environment, "integration")


def acceptance_results(doc: dict) -> dict[str, set[str]]:
    """An AC passes only when all its declared items pass in this run."""
    summary = summarize_acceptance_claims([doc])
    return {key: summary[key] for key in ("covered_acs", "passed_acs", "failed_acs")}


def summarize_acceptance_claims(claims: list[dict]) -> dict[str, set[str]]:
    """Aggregate selected current records without discarding cases or their provenance."""
    keys = ("covered_acs", "passed_acs", "failed_acs", "browser_covered_acs", "browser_passed_acs", "integration_covered_acs", "accepted_acs")
    summary = {key: set() for key in keys}
    groups = {}
    for claim in claims:
        for item in claim.get("items", []):
            groups.setdefault((claim["baseline_version"], item["acceptance_ref"].upper()), []).append((item, claim))
    def observed(item):
        return item["result"] in {"pass", "fail"} and item["actual_result"].strip() and item["evidence_refs"]
    for (_, ref), rows in groups.items():
        cases = {}
        for item, claim in rows:
            cases.setdefault((item["id"], tuple(sorted(item["requirement_refs"]))), []).append((item, claim))
        if all(observed(item) for item, _ in rows):
            summary["covered_acs"].add(ref)
        passed = all(item["result"] == "pass" and observed(item) for item, _ in rows)
        if passed:
            summary["passed_acs"].add(ref)
        if any(item["result"] in {"fail", "blocked"} and item["actual_result"].strip() for item, _ in rows):
            summary["failed_acs"].add(ref)
        for key, environment, require_pass in (("browser_covered_acs", "browser", False), ("browser_passed_acs", "browser", True), ("integration_covered_acs", "integration", False)):
            scoped = [[item for item, claim in entries if claim.get(environment)] for entries in cases.values()]
            if all(entries and all(observed(item) and (not require_pass or item["result"] == "pass") for item in entries) for entries in scoped):
                summary[key].add(ref)
        signed_cases = all(any(claim.get("conclusive") and claim.get("conclusion") == "accepted" for _, claim in entries) for entries in cases.values())
        opposing_conclusion = any(claim.get("conclusion") in {"accepted_with_conditions", "rejected"} for _, claim in rows)
        if passed and signed_cases and not opposing_conclusion:
            summary["accepted_acs"].add(ref)
    return summary


def _current_links(ids: PrdIds, registers: dict[Path, dict], version: str) -> dict[str, list[tuple[str, set[str]]]]:
    """The gate may supply already validated registers. They cannot define missing PRD IDs."""
    links = {ref: [(f"规格第 {line} 行", targets) for line, targets in declarations]
             for ref, declarations in ids.acceptance_links.items()}
    for path, register in registers.items():
        if register.get("current_baseline", version) != version:
            continue
        for item in register["requirements"]:
            if (item["baseline_version"] == version and item["acceptance_refs"]
                    and item["stage"] in {"baselined", "acceptance", "accepted", "closed"}):
                links.setdefault(item["id"], []).append((f"登记册 {path}", set(item["acceptance_refs"])))
    return links


def validate_acceptance_document(doc: object, path: Path, baseline: Path | None = None, *,
                                 unchecked_pairs: list[str] | None = None,
                                 registers: dict[Path, dict] | None = None,
                                 read_baseline: Callable[[Path], str] = read_utf8_input) -> list[dict[str, str]]:
    """One semantic authority for the standalone CLI and the composed gate."""
    schema = json.loads(SCHEMA.read_text(encoding="utf-8"))
    issues = [
        dict(code="ACCEPTANCE-SCHEMA", ref='.'.join(str(part) for part in error.path) or '<root>', message=error.message)
        for error in Draft202012Validator(schema, format_checker=FormatChecker()).iter_errors(doc)
    ]
    if issues:
        return issues
    def add(code, message, ref=""):
        issues.append(dict(code=code, message=message, ref=ref))
    if baseline is not None:
        try:
            raw = read_baseline(baseline)
            metadata = markdown_frontmatter(raw.lstrip("\ufeff"))
        except (OSError, ValueError) as exc:
            add("ACCEPTANCE-BASELINE-READ", f"无法读取指定的需求基线：{exc}", str(baseline))
            return issues
        if hashlib.sha256(raw.encode("utf-8")).hexdigest() != doc.get("baseline_hash"):
            add("ACCEPTANCE-BASELINE-HASH", "本次规格与记录中的 baseline_hash 不匹配或记录缺少摘要。", "baseline_hash")
        if str(metadata.get("baseline_version", "")) != doc["baseline_version"]:
            add("ACCEPTANCE-BASELINE-VERSION", "指定规格与验收记录的 baseline_version 不一致或规格未声明版本。", "baseline_version")
        ids = collect_prd_ids(raw)
        links = _current_links(ids, registers or {}, doc["baseline_version"])
        for item in doc["items"]:
            ac = item["acceptance_ref"]
            if ac not in ids.defined:
                add("ACCEPTANCE-BASELINE-AC", f"{item['id']} 的验收条件在指定规格中没有定义。请核对验收项及适用范围。", ac)
            for requirement in item["requirement_refs"]:
                if requirement not in ids.defined:
                    add("ACCEPTANCE-BASELINE-REQ",
                        f"{item['id']} 引用的需求在指定规格中没有定义。请核对本次验收对象及规格范围。",
                        requirement)
                    continue
                if ac not in ids.defined:
                    continue
                # The owner of an explicit list constrains only its own links.
                # An AC may apply to several requirements, and vice versa.
                pair = f"{item['id']} / {ac} / {requirement}"
                for owner, target in ((ac, requirement), (requirement, ac)):
                    for source, targets in links.get(owner, []):
                        if target not in targets:
                            add("ACCEPTANCE-BASELINE-MAPPING",
                                f"{source}中 {owner} 的对应项为 {', '.join(sorted(targets))}，"
                                f"不含 {target}。请按实际执行对象核对记录和本次规格中的对应关系。", pair)
                if unchecked_pairs is not None and ac not in links and requirement not in links:
                    unchecked_pairs.append(pair)
    if execution_denied(str(doc.get('environment', '')), doc.get('execution_type')):
        add("ACCEPTANCE-EXECUTION-CONFLICT", "execution_type 与环境中的未执行声明冲突；按实际执行修正，不升级证据等级")
    for message in validate_evidence_refs(doc, path, verify_local=baseline is not None):
        add("ACCEPTANCE-EVIDENCE-INVALID", message)
    items = doc.get("items", [])
    seen = set()
    for item in items:
        if item['id'] in seen:
            add("ACCEPTANCE-DUPLICATE-ITEM", "验收项 ID 重复，不能覆盖先前结果", item['id'])
        seen.add(item['id'])
        if item.get('result') == 'pass' and not meaningful(item.get('actual_result')):
            add("ACCEPTANCE-PASS-NO-EVIDENCE", "pass 项必须填写实际结果和证据引用", item['id'])
        elif item.get('result') in {'fail', 'blocked'} and not meaningful(item.get('actual_result')):
            add("ACCEPTANCE-RESULT-MISSING", "失败或阻塞项须记录实际结果/阻塞原因，不能用空白结果升级验证状态", item['id'])
    conclusion = doc.get("conclusion")
    accepted = conclusion in {"accepted", "accepted_with_conditions"}
    if accepted and not any(item['result'] in {'pass', 'fail'} for item in items):
        add("ACCEPTANCE-NO-EXECUTION", "没有已执行项，不能形成验收接受结论；全部为可选项也不等于已经执行")
    incomplete = [item.get("id") for item in items if item.get("mandatory") and item.get("result") != "pass"]
    if accepted and incomplete:
        add("ACCEPTANCE-INCOMPLETE-CONCLUSION", "接受结论仍有未通过的 mandatory 项；条件不能代替关键验收", ", ".join(incomplete))
    if conclusion == "accepted_with_conditions" and not doc.get("conditions"):
        add("ACCEPTANCE-CONDITION-MISSING", "accepted_with_conditions 必须填写条件、责任人和完成标准")
    if accepted and not doc.get("sign_offs"):
        add("ACCEPTANCE-SIGNOFF-MISSING", f"{conclusion} 必须包含签署记录")
    if accepted:
        missing_signoff_evidence = [
            str(item.get("actor", "<unknown>"))
            for item in doc.get("sign_offs", [])
            if isinstance(item, dict) and not str(item.get("evidence_ref", "")).strip()
        ]
        if missing_signoff_evidence:
            add("ACCEPTANCE-SIGNOFF-NO-EVIDENCE", "接受结论存在未绑定证据的签署", ", ".join(missing_signoff_evidence))
    sign_offs = doc.get("sign_offs", [])
    rejected_sign_offs = [item.get("actor") for item in sign_offs if isinstance(item, dict) and item.get("decision") == "reject"]
    if accepted and rejected_sign_offs:
        add("ACCEPTANCE-SIGNOFF-CONFLICT", "接受结论与拒绝签署冲突", ", ".join(rejected_sign_offs))
    conditional = any(item.get('decision') == 'approve_with_conditions' for item in sign_offs)
    if accepted and conditional and not doc.get('conditions'):
        add("ACCEPTANCE-CONDITION-MISSING", "有条件签署必须保留条件、责任人和完成标准")
    if conclusion == 'accepted' and (conditional or doc.get('conditions')):
        add("ACCEPTANCE-CONDITION-CONFLICT", "记录仍有条件，不能声明无条件 accepted；保留有条件结论或引用条件已解除的实际签认")
    blockers = [item['id'] for item in doc.get('residual_issues', []) if item.get('disposition') == 'fix_before_acceptance']
    if accepted and blockers:
        add("ACCEPTANCE-RESIDUAL-BLOCK", "仍有验收前必须修复的问题；处理或记录真实的范围/处置变更后再接受", ', '.join(blockers))
    return issues


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("document", type=Path)
    parser.add_argument("--baseline", type=Path, help="compare a current Markdown requirement, its version, hash and acceptance references")
    args = parser.parse_args()
    try:
        doc = yaml.safe_load(args.document.read_text(encoding="utf-8-sig"))
    except (OSError, UnicodeError, yaml.YAMLError) as exc:
        print(f"FAIL: ACCEPTANCE-INPUT {args.document}: {input_error_detail(exc)}; 检查路径、UTF-8 编码及 YAML 缩进后重跑。")
        return 1
    unchecked_pairs = []
    issues = validate_acceptance_document(doc, args.document, args.baseline, unchecked_pairs=unchecked_pairs)
    for pair in unchecked_pairs:
        print(f"INFO: {pair} 未定位到明确的机器映射，未核对需求与验收条件的对应关系。请对照原规格确认。")
    if issues:
        for item in issues:
            print(f"FAIL: {item['code']} {item['ref']}: {item['message']}")
        return 1
    scope = "已比对指定规格并核对适用的本地回执引用" if args.baseline else "仅检查记录中的声明与引用，未比对当前规格"
    for row in receipt_scope(doc, args.document):
        for ref, labels in row.get("identifier_conflicts", {}).items():
            print(f"INFO: {row['item']} 与 {ref} 的“{'、'.join(labels)}”编号不同，请核实是否同一对象。")
        print(f"INFO: {row['item']} / {row['acceptance_ref']} / {', '.join(row['requirement_refs'])} "
              f"请对照 {', '.join(row['evidence_refs'])} 核实回执内容是否支持本次对象及动作。")
    print(f"PASS: {doc.get('run_id')} {scope}（记录结论：{doc.get('conclusion')}）；未核实执行及签认的真实性")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
