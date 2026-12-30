"""A definition, a declared REQ/AC link and a signed result are different claims."""
import hashlib
import json
from pathlib import Path
import sys

import pytest
import yaml

from test_evidence_scope_regressions import run_cli, save, write_run

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
from quality_gate import Gate, collect_acceptance_claims
from validators.validate_prd_semantics import check_dangling_refs, collect_defined_ids

CLI = "validators/validate_acceptance_run.py"


def baseline_run(folder, body, *, metadata=None, refs=("REQ-A",)):
    path, run = write_run(folder, ac="AC-SAVE", conclusion="accepted")
    baseline = folder / "规格 甲.md"
    header = yaml.safe_dump(dict(baseline_version=run["baseline_version"], **(metadata or {})))
    raw = f"---\n{header}---\n{body}\n"
    baseline.write_text(raw, encoding="utf-8")
    run["baseline_hash"] = hashlib.sha256(raw.encode("utf-8")).hexdigest()
    run["items"][0]["requirement_refs"] = list(refs)
    save(path, run)
    return baseline, path, run


@pytest.mark.parametrize("mention", [
    "本次不涉及 REQ-OTHER（旧版采购流程），该需求未纳入本规格。",
    "本期不包含 REQ-OTHER(采购)。",
    "本次不涉及需求 REQ-OTHER（采购）。",
    "本期不涉及 REQ-OLD（采购）、REQ-OTHER（付款）。",
    "REQ-OTHER（本次不涉及）",
    "## 本次范围外：REQ-OTHER（采购）",
    "## 范围外\n- REQ-OTHER（采购）\n## 需求\n- REQ-NEW（提交）",
    "- REQ-OTHER（采购）不在本次范围内。",
    "| 编号 | 说明 |\n|---|---|\n| REQ-OTHER | 本次不涉及 |",
    "| 编号 | 引用 |\n|---|---|\n| REQ-OTHER-EXTRA | REQ-OTHER |",
    "Out of scope: REQ-OTHER (retired).",
    "详见 REQ-OTHER（采购）。",
    "范围外 AC-OTHER（采购）",
    "---\nout_of_scope: [REQ-OTHER]\nnotes: AC-OTHER\n---",
    "---\nrequirements: [{id: REQ-OTHER, stage: superseded}]\n---",
    "- id: REQ-OTHER\n  scope_status: out_of_scope",
    "---\nacceptance: [{id: AC-SAVE, requirement_refs: [REQ-OTHER]}]\n---",
    "```yaml\n- id: REQ-A\n  acceptance_refs: [AC-OTHER]\n```",
    "- id: AC-SAVE\n  requirement_refs:\n    - REQ-OTHER",
])
def test_mentions_do_not_define_a_target(mention):
    assert not {"REQ-OTHER", "AC-OTHER"} & collect_defined_ids(mention)


def test_keep_positive_annotation_and_bound_the_exclusion_to_the_mentioned_object():
    text = ("REQ-A（不涉及自动退款的提交）。本次不涉及 REQ-OTHER（采购）。\n"
            "AC-SAVE(拒绝重复提交)。详见 AC-NO（采购）。\n"
            "## 付款（REQ-PAY）\n- REQ-C（仅备注）\n"
            "REQ-D（保存）不涉及 REQ-OLD（付款）。")
    assert collect_defined_ids(text) == {"REQ-A", "AC-SAVE", "REQ-PAY", "REQ-C", "REQ-D"}
    assert any(f.severity == "BLOCK" and f.ref.startswith("AC-NO@") for f in check_dangling_refs(text))


def gate_output(baseline, path, *extra):
    result = run_cli("ai_delivery_spec_cli.py", "gate", "--profile", "prd", "--prd", baseline,
                     "--acceptance-run", path, "--format", "json", *extra)
    assert result.stdout, result.stderr
    return json.loads(result.stdout)


def test_legacy_and_exclusion_at_both_public_entries(tmp_path):
    baseline, path, run = baseline_run(tmp_path,
        "## REQ-A 提交\n场景编号：AC-SAVE\n本次不涉及 REQ-OTHER（旧版采购流程），该需求未纳入本规格。",
        refs=("REQ-A", "REQ-OTHER"))
    for expected in ("ACCEPTANCE-BASELINE-REQ", "ACCEPTANCE-BASELINE-HASH"):
        assert run_cli(CLI, path).returncode == 0  # A separately read historical record.
        result = run_cli(CLI, path, "--baseline", baseline)
        assert result.returncode == 1 and expected in result.stdout
        report = gate_output(baseline, path)
        assert expected in {item["code"] for item in report["findings"]}
        assert report["metrics"]["acceptance_run_evidenced_acs"] == 0
        assert not report["metrics"]["acceptance_run_conclusive"]
        if "baseline_hash" in run:
            del run["baseline_hash"]
            run["items"][0]["requirement_refs"] = ["REQ-A"]
            save(path, run)


@pytest.mark.parametrize("body, metadata", [
    ("## REQ-A\n## REQ-B\n## 需求追溯索引\n| 标识 | 定义及适用范围 |\n|---|---|\n| AC-SAVE | 仅适用于 REQ-A，详见模块一 |", {}),
    ("## REQ-A\n## REQ-B\n| 编号 | 范围 |\n|---|---|\n| AC-SAVE | 仅适用于 REQ-A 的全部正反用例 |", {}),
    ("## REQ-A 提交\n## REQ-B 付款\n```yaml\n- id: AC-SAVE\n  requirement_refs:\n    - REQ-A\n```", {}),
    ("## REQ-A 提交\n## REQ-B 付款\n- id: AC-SAVE\n  title: 保存\n  requirement_refs:\n    - REQ-A", {}),
    ("```json\n[{\"id\":\"REQ-A\"},{\"id\":\"REQ-B\"},{\"id\":\"AC-SAVE\",\"requirement_refs\":[\"REQ-A\"]}]\n```", {}),
    ("场景编号：AC-SAVE", {"requirements": [
        {"id": "REQ-A", "acceptance_refs": ["AC-SAVE"]}, {"id": "REQ-B", "acceptance_refs": ["AC-PAY"]}]}),
    ("## REQ-A\n## REQ-B", {"acceptance": [{"id": "AC-SAVE", "requirement_refs": ["REQ-A"]}]}),
])
def test_valid_ids_cannot_mask_a_wrong_mapping_at_either_entry(tmp_path, body, metadata):
    baseline, path, run = baseline_run(tmp_path, body, metadata=metadata, refs=("REQ-A", "REQ-B"))
    assert run_cli(CLI, path).returncode == 0
    result = run_cli(CLI, path, "--baseline", baseline)
    assert result.returncode == 1 and "ACCEPTANCE-BASELINE-MAPPING" in result.stdout
    assert all(ref in result.stdout for ref in ("ARITEM-CORE-001", "AC-SAVE", "REQ-B"))
    gate = Gate()
    assert not collect_acceptance_claims(gate, [path], baseline)
    assert {f.code for f in gate.findings} == {"ACCEPTANCE-BASELINE-MAPPING"}
    run["items"][0]["requirement_refs"] = ["REQ-A"]
    save(path, run)
    assert run_cli(CLI, path, "--baseline", baseline).returncode == 0
    assert collect_acceptance_claims(Gate(), [path], baseline)


@pytest.mark.parametrize("refs", [("REQ-A",), ("REQ-B",), ("REQ-A", "REQ-B")])
def test_shared_ac_can_be_used_for_each_named_requirement(tmp_path, refs):
    baseline, path, _ = baseline_run(tmp_path, "```yaml\nid: AC-SAVE\nrequirement_refs: [REQ-A, REQ-B]\n```",
        metadata={"requirement_ids": ["REQ-A", "REQ-B"]}, refs=refs)
    result = run_cli(CLI, path, "--baseline", baseline)
    assert result.returncode == 0 and "未核对" not in result.stdout
    assert collect_acceptance_claims(Gate(), [path], baseline)


def test_only_an_explicit_table_scope_can_limit_the_named_owners():
    from validators.validate_prd_semantics import collect_prd_ids
    index = "| 编号 | 范围 |\n|---|---|\n| AC-X | {} |"
    for text in ("参见 REQ-A", "适用于 REQ-A", "仅适用于 REQ-A 或 REQ-B", "示例仅适用于 REQ-A"):
        assert not collect_prd_ids(index.format(text)).acceptance_links
    row = index.format("仅适用于 REQ-A、REQ-B 的验收项")
    assert collect_prd_ids(row).acceptance_links["AC-X"] == [(3, {"REQ-A", "REQ-B"})]


def test_unmapped_prose_is_reported_without_inventing_an_owner_or_requiring_a_new_table(tmp_path):
    baseline, path, _ = baseline_run(tmp_path, "## REQ-A\n## REQ-B\n场景编号：AC-SAVE")
    result = run_cli(CLI, path, "--baseline", baseline)
    assert result.returncode == 0 and "未核对" in result.stdout and "REQ-A" in result.stdout
    report = gate_output(baseline, path)
    assert report["metrics"]["acceptance_run_evidenced_acs"] == 1
    assert any("未核对" in text and "REQ-A" in text for text in report["not_proven"])


def test_register_only_constrains_its_explicit_current_links(tmp_path):
    baseline, path, run = baseline_run(tmp_path, "## REQ-A\n场景编号：AC-SAVE\n场景编号：AC-PAY")
    register_path = tmp_path / "登记册.yaml"
    register = yaml.safe_load((ROOT / "references/templates/requirement-register-template.yaml").read_text("utf-8"))
    register["current_baseline"] = run["baseline_version"]
    req = register["requirements"][0]
    req.update(id="REQ-A", baseline_version=run["baseline_version"], stage="baselined",
               behavior_refs=["ACT-SAVE"], acceptance_refs=["AC-PAY"])
    save(register_path, register)
    report = gate_output(baseline, path, "--requirement", register_path)
    assert "ACCEPTANCE-BASELINE-MAPPING" in {item["code"] for item in report["findings"]}
    assert report["metrics"]["acceptance_run_items"] == 0
    main = Gate()
    main.check_requirement(register_path)
    assert not collect_acceptance_claims(main, [path], baseline)
    assert {item.code for item in main.findings} == {"ACCEPTANCE-BASELINE-MAPPING"}
    for version, ac, expected_unknown in [("0.9", "AC-PAY", True), ("1.1", "AC-SAVE", False)]:
        req.update(baseline_version=version, acceptance_refs=[ac])
        save(register_path, register)
        report = gate_output(baseline, path, "--requirement", register_path)
        assert report["metrics"]["acceptance_run_items"] == 1
        assert bool(report["metrics"].get("acceptance_unchecked_pairs")) == expected_unknown


def test_handoff_uses_the_same_ac_definition_index(tmp_path):
    baseline, proto = tmp_path / "baseline.md", tmp_path / "prototype.html"
    proto.write_text('<button data-ac="AC-SAVE">保存</button>', encoding="utf-8")
    for body, missing in [
        ("范围外 AC-SAVE（旧保存）。", True),
        ('```json\n[{"id":"AC-SAVE","requirement_refs":["REQ-A"]}]\n```', False),
    ]:
        baseline.write_text(body, encoding="utf-8")
        gate = Gate()
        gate.check_handoff(baseline, [proto], "L3")
        codes = {item.code for item in gate.findings}
        assert ("HANDOFF-PROTOTYPE-AC-NOT-IN-PRD" in codes) == missing
        assert ("HANDOFF-PROTOTYPE-AC-NOT-MACHINE-DEFINED" in codes) == missing


def test_one_correct_direction_cannot_overrule_an_explicit_contradiction(tmp_path):
    baseline, path, _ = baseline_run(tmp_path, "## REQ-A\n场景编号：AC-SAVE", metadata={
        "requirements": [{"id": "REQ-A", "acceptance_refs": ["AC-SAVE"]}],
        "acceptance": [{"id": "AC-SAVE", "requirement_refs": ["REQ-B"]}],
    })
    gate = Gate()
    assert not collect_acceptance_claims(gate, [path], baseline)
    assert {item.code for item in gate.findings} == {"ACCEPTANCE-BASELINE-MAPPING"}
