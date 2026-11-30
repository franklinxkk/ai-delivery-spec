"""Compare impact candidates with independently recorded trace edges."""

from collections import defaultdict
from pathlib import Path
import subprocess
import sys

import pytest
import yaml


ROOT = Path(__file__).resolve().parents[2]
PUBLISHING = ROOT / "maintainer/examples/publishing-learning-v5/delivery/truth/product-truth.yaml"
sys.path.insert(0, str(ROOT / "scripts"))
from analyze_change_impact import analyze, graph_from_truth
from build_traceability_ledger import build
from change_package_contract import ChangeContractError
from manage_execution_state import truth_ids as scope_ids
from validators.validate_projection_consistency import truth_ids as projection_ids
from validators.validate_product_truth import semantic_failures


def impact(document, seed, depth=1):
    return analyze(document, {"seed_refs": [seed]}, depth)


def test_every_publishing_record_matches_direct_ledger_neighbors():
    truth = yaml.safe_load(PUBLISHING.read_bytes())
    ledger = build(truth, "publishing")
    expected = defaultdict(set)
    for edge in ledger["edges"]:
        source, target = edge["from_id"], edge["to_id"]
        expected[source].add(target)
        expected[target].add(source)
    for orphan in ledger["orphans"]:
        expected[orphan["id"]] = set()

    assert "ACT-CODE-ACTIVATE" in expected["FLOW-ACTIVATE-001"]
    for document in (truth, ledger):
        assert graph_from_truth(document) == expected
        for seed, neighbors in expected.items():
            result = impact(document, seed)
            assert not result["missing_seed_refs"] and result["authority"] == "candidate_only"
            direct = {item["ref"] for item in result["affected"] if item["impact"] == "direct"}
            assert direct == neighbors - {seed}, seed


def test_special_fields_nested_ownership_root_anchors_and_paths():
    truth = {
        "truth_id": "TRUTH-A", "global_ref": "REQ-A",
        "items": [{"id": "REQ-A", "description": "ROLE-A", "supersedes": "REQ-OLD"},
                  {"id": "REQ-OLD"}, {"id": "ROLE-A"},
                  {"id": "FLD-A", "nested": [{"editable_by": ["ROLE-A"]},
                                             {"id": "CHILD-A", "owner_ref": "TRUTH-A"}]}],
    }
    for document in (truth, build(truth, "baseline")):
        graph = graph_from_truth(document)
        assert graph["REQ-A"] == {"TRUTH-A", "REQ-OLD"}
        assert graph["TRUTH-A"] == {"CHILD-A", "REQ-A"}
        assert graph["ROLE-A"] == {"FLD-A"}
        assert "CHILD-A" not in graph["FLD-A"]
    candidate = next(row for row in impact(truth, "FLD-A")["affected"] if row["impact"] == "direct")
    assert candidate["dependency_path"] == ["FLD-A", "ROLE-A"]
    assert candidate["edge_sources"] == [["$.items[3].nested[0].editable_by[0]"]]
    assert impact(truth, "FLD-A", 0)["coverage"]["frontier_refs"] == ["FLD-A"]


def test_external_records_and_dangling_references_match_in_truth_and_ledger():
    truth = {"items": [
        {"id": "REQ-A", "links": {"source_refs": ["SRC-MISSING"], "review_refs": ["REVIEW-A", "REQ-B"],
                                 "change_refs": ["CHG-A"], "secret_refs": ["SECRET-A", "invalid synthetic locator"]}},
        {"id": "REQ-B", "owner_ref": "UNRELATED-MISSING"}, {"id": "REVIEW-A"},
    ]}
    for document in (truth, build(truth, "baseline")):
        result = impact(document, "REQ-A")
        assert [candidate["ref"] for candidate in result["affected"]] == ["REQ-A"]
        coverage = result["coverage"]
        assert {ref["ref"] for ref in coverage["unverified_external_refs"]} == {"REVIEW-A", "CHG-A", "SECRET-A"}
        assert {ref["ref"] for ref in coverage["unresolved_refs"]} == {
            "SRC-MISSING", "REQ-B", "<invalid secret locator>"}
        assert coverage["unresolved_outside_slice_count"] == 1
        assert all(ref["owner"] == "REQ-A" and ref["source"] in ref["location"]
                   for ref in coverage["unresolved_refs"] + coverage["unverified_external_refs"])
        assert "invalid synthetic locator" not in yaml.safe_dump(result)

    root_only = {"truth_id": "TRUTH-A", "owner_ref": "MISSING-OWNER"}
    for document in (root_only, build(root_only, "baseline")):
        result = impact(document, "TRUTH-A")
        assert not result["missing_seed_refs"]
        assert result["coverage"]["unresolved_refs"][0]["ref"] == "MISSING-OWNER"


@pytest.mark.parametrize(("field", "value", "suffix"), [
    ("supersedes", [], ""), ("owner_ref", None, ""), ("editable_by", "ROLE-A", ""),
    ("source_refs", ["SRC-A", {"id": "FAKE-NODE"}], "[1]"), ("secret_refs", ["  "], "[0]"),
])
def test_bad_reference_shapes_keep_the_field_and_location(field, value, suffix):
    truth = {"items": [{"id": "REQ-A", "child": {field: value}}, {"id": "SRC-A"}]}
    path = f"items[0].child.{field}{suffix}"
    with pytest.raises(ChangeContractError) as exc:
        impact(truth, "REQ-A")
    assert path in str(exc.value)
    ledger = build(truth, "baseline")
    assert ledger["unresolved_refs"] == [{
        "from_id": "REQ-A", "source": field, "to_id": "<invalid reference>", "path": path,
    }]
    assert f"malformed {field} at {path}" in semantic_failures(truth)
    assert "FAKE-NODE" not in graph_from_truth(ledger)
    assert impact(ledger, "REQ-A")["coverage"]["unresolved_refs"][0]["location"] == "$." + path


def test_open_extension_with_malformed_refs_fails_validation_and_trace(tmp_path):
    truth = yaml.safe_load(PUBLISHING.read_bytes())
    truth["flows"][0]["steps"][0]["extension_refs"] = {"id": "FAKE-NODE"}
    truth_path, ledger_path = tmp_path / "truth.yaml", tmp_path / "trace.yaml"
    truth_path.write_text(yaml.safe_dump(truth), encoding="utf-8")
    for script, args in (
        ("validators/validate_product_truth.py", [truth_path]),
        ("ai_delivery_spec_cli.py", ["trace", "--truth", truth_path, "--output", ledger_path]),
        ("validators/validate_traceability_ledger.py", [ledger_path]),
    ):
        run = subprocess.run([sys.executable, "-B", str(ROOT / "scripts" / script), *args],
                             capture_output=True, encoding="utf-8", errors="replace")
        assert run.returncode == 1, run.stdout + run.stderr
        assert "flows[0].steps[0].extension_refs" in run.stdout and "FAKE-NODE" not in run.stdout

    assert "FAKE-NODE" not in projection_ids(truth)
    assert "FAKE-NODE" in scope_ids(truth, "discovery_contract")
    state_path, checkpoint = tmp_path / "state.yaml", tmp_path / "checkpoint.yaml"
    state_tool = [sys.executable, "-B", str(ROOT / "scripts/manage_execution_state.py")]
    for args, output in (
        (["create", "--truth", truth_path, "--config", ROOT / "examples/spec.config.example.yaml"], state_path),
        (["checkpoint", "--state", state_path, "--truth", truth_path], checkpoint),
    ):
        run = subprocess.run([*state_tool, *args, "--output", output], capture_output=True,
                             encoding="utf-8", errors="replace")
        assert run.returncode == 0, run.stdout + run.stderr
        allowed = set(yaml.safe_load(output.read_bytes())["access_scope"]["allowed_ids"])
        assert allowed == projection_ids(truth)
        assert {truth["truth_id"], truth["flows"][0]["id"]} <= allowed


def test_dependency_input_bounds_shape_and_alias_expansion():
    cycle = {}
    cycle["child"] = cycle
    with pytest.raises(ChangeContractError, match="recursive container"):
        graph_from_truth(cycle)
    with pytest.raises(ChangeContractError, match="truth_id"):
        impact({"truth_id": [], "items": [{"id": "REQ-A"}], "owner_ref": "REQ-A"}, "REQ-A")
    shared = {"role_ref": "ROLE-A"}
    truth = {"items": [{"id": key, "details": shared} for key in ("REQ-A", "REQ-B")] + [{"id": "ROLE-A"}]}
    assert graph_from_truth(truth)["ROLE-A"] == {"REQ-A", "REQ-B"}
    repeated = []
    for _ in range(17):
        repeated = [repeated, repeated]
    with pytest.raises(ChangeContractError, match="100000"):
        graph_from_truth({"nodes": repeated})


def test_impact_cli_exit_codes_and_legacy_index_only_inputs(tmp_path):
    truth_path, change_path = tmp_path / "truth.yaml", tmp_path / "change.yaml"
    change_path.write_text("seed_refs: [REQ-A]", encoding="utf-8")
    command = [sys.executable, "-B", str(ROOT / "scripts/ai_delivery_spec_cli.py"),
               "impact", "--truth", str(truth_path), "--change", str(change_path)]
    for document, code, expected in [
        ({"forward_index": {"REQ-A": ["ACT-A"]}}, 0, "ACT-A"),
        ({"items": [{"id": "REQ-A", "nested": {"action_ref": "ACT-MISSING"}}]}, 1, "ACT-MISSING"),
        ({"items": [{"id": "REQ-A", "nested": {"supersedes": {}}}]}, 2, "$.items[0].nested.supersedes"),
    ]:
        truth_path.write_text(yaml.safe_dump(document), encoding="utf-8")
        result = subprocess.run(command, capture_output=True, encoding="utf-8", errors="replace")
        assert (result.returncode, expected in result.stdout) == (code, True), result.stdout + result.stderr
        assert "Traceback" not in result.stdout + result.stderr
