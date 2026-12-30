"""Check what callers actually receive from a scoped Product Truth export."""

import json
import subprocess
import sys
from pathlib import Path

import pytest
import yaml


ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = ROOT / "scripts"
PUBLISHING = ROOT / "maintainer/examples/publishing-learning-v5/delivery/truth/product-truth.yaml"
sys.path.insert(0, str(SCRIPTS))
from manage_execution_state import object_hash
from query_product_truth import make_slice
from truth_references import iter_references


def record_ids(value):
    if isinstance(value, dict):
        if isinstance(value.get("id"), str):
            yield value["id"]
        for child in value.values():
            yield from record_ids(child)
    elif isinstance(value, list):
        for child in value:
            yield from record_ids(child)


def payload(document):
    return {key: document[key] for key in ("product", "delivery_context", "items")}


@pytest.fixture
def publishing():
    return yaml.safe_load(PUBLISHING.read_bytes())


@pytest.mark.parametrize("reverse", [False, True])
@pytest.mark.parametrize("seed_only", [False, True])
def test_every_publishing_seed_has_an_accurate_report_and_scoped_payload(publishing, reverse, seed_only):
    root_id = publishing["truth_id"]
    seeds = [row for rows in publishing.values() if isinstance(rows, list)
             for row in rows if isinstance(row, dict) and "id" in row]
    statuses = set()
    for row in seeds:
        seed = row["id"]
        scope = {seed} if seed_only else None
        result = make_slice(publishing, [seed], reverse, scope)
        exported = payload(result)
        emitted = set(record_ids(exported))
        assert seed in emitted, seed
        assert all(ref.target in emitted | {root_id}
                   for ref in iter_references(exported) if not ref.external), seed
        expected = "complete"
        if seed_only:
            assert emitted == {seed}, seed
            nested_records = set(record_ids(row)) - {seed}
            cross_refs = [ref for ref in iter_references(row)
                          if ref.owner == seed and not ref.external and ref.target not in {seed, root_id}]
            if nested_records or cross_refs:
                expected = "partial"
        closure = result["closure"]
        assert closure["status"] == expected, seed
        assert closure["emitted_internal_refs_resolved"] is True, seed
        reasons = {gap["reason"] for gap in closure["gaps"]}
        assert reasons == ({"outside_scope"} if expected == "partial" else set()), seed
        statuses.add(closure["status"])
    assert statuses == ({"complete", "partial"} if seed_only else {"complete"})


def test_unrestricted_context_references_are_closed_in_the_final_payload(publishing):
    seed = publishing["integrations"][0]["id"]
    result = make_slice(publishing, [seed], False)
    exported = payload(result)
    assert exported["product"] == publishing["product"]
    assert exported["delivery_context"] == publishing["delivery_context"]
    ids = set(record_ids(exported))
    assert ids == {seed, "METRIC-ACTIVATION-001", "SRC-PUBLISHING-REQ-001"}
    assert all(ref.target in ids | {result["source_truth_id"]}
               for ref in iter_references(exported) if not ref.external)
    assert result["closure"]["status"] == "complete"
    assert not result["closure"]["gaps"]
    assert make_slice(publishing, [seed], False) == result


@pytest.mark.parametrize("reverse", [False, True])
def test_only_authorized_records_are_exported_even_inside_context_and_views(publishing, reverse):
    view = publishing["views"][0]
    seed = view["id"]
    result = make_slice(publishing, [seed], reverse, {seed})
    assert set(record_ids(payload(result))) == {seed}
    text = yaml.safe_dump(result, allow_unicode=True)
    assert view["regions"][0]["content"] not in text
    assert publishing["product"]["success_metrics"][0]["caliber"] not in text
    assert publishing["product"]["outcome"] not in text
    assert publishing["delivery_context"]["customer_profile"] != result["delivery_context"].get("customer_profile")
    assert result["closure"]["status"] == "partial"
    assert {gap["reason"] for gap in result["closure"]["gaps"]} == {"outside_scope"}
    assert all("to_id" not in gap for gap in result["closure"]["gaps"])


def test_reverse_edges_are_limited_to_visible_records():
    truth = {
        "sources": [{"id": "SRC-A"}],
        "requirements": [{"id": "REQ-A", "source_refs": ["SRC-A"]},
                         {"id": "REQ-B", "source_refs": ["SRC-A"]}],
        "roles": [{"id": "ROLE-A", "name": "SRC-A"}],
    }
    scope = {"SRC-A", "REQ-A", "ROLE-A"}
    for reverse, expected in ((False, {"SRC-A"}), (True, {"SRC-A", "REQ-A"})):
        result = make_slice(truth, ["SRC-A"], reverse, scope)
        assert set(record_ids(payload(result))) == expected
        assert result["closure"]["status"] == "complete"
        assert "REQ-B" not in json.dumps(result)


def test_multiple_seeds_keep_sorted_collection_rows_and_formal_transitive_edges():
    truth = {
        "requirements": [{"id": "REQ-Z", "behavior_refs": ["FLD-CODE"]},
                         {"id": "REQ-A", "behavior_refs": ["FLD-CODE"]}],
        "fields": [{"id": "FLD-CODE", "editable_by": ["ROLE-EDITOR"]}],
        "roles": [{"id": "ROLE-EDITOR"}],
    }
    result = make_slice(truth, ["REQ-Z", "REQ-A"], False)
    assert [row["id"] for row in result["items"]["requirements"]] == ["REQ-A", "REQ-Z"]
    assert set(record_ids(payload(result))) == {"REQ-A", "REQ-Z", "FLD-CODE", "ROLE-EDITOR"}
    assert result["closure"]["status"] == "complete"
    with pytest.raises(ValueError):
        make_slice(truth, ["REQ-A", "REQ-UNKNOWN"], False)


def test_nested_targets_require_their_ancestors_and_keep_collection_shape():
    truth = {
        "requirements": [{"id": "REQ-A", "behavior_refs": ["REG-INNER"]}],
        "views": [{"id": "VIEW-A", "regions": [
            {"id": "REG-OUTER", "children": [{"id": "REG-INNER", "name": "inner body"}]},
            {"id": "REG-SIBLING", "name": "sibling body"},
        ]}],
    }
    restricted = {"REQ-A", "VIEW-A", "REG-INNER"}
    for reverse in (False, True):
        result = make_slice(truth, ["REQ-A"], reverse, restricted)
        assert result["closure"]["status"] == "partial"
        assert not {"REG-OUTER", "REG-INNER", "REG-SIBLING"} & set(record_ids(payload(result)))
        assert "inner body" not in json.dumps(result)
        with pytest.raises(ValueError):
            make_slice(truth, ["REG-INNER"], reverse, restricted)
        result = make_slice(truth, ["REG-INNER"], reverse, restricted | {"REG-OUTER"})
        view = result["items"]["views"][0]
        assert view["id"] == "VIEW-A"
        assert view["regions"] == [{"id": "REG-OUTER", "children": [{"id": "REG-INNER", "name": "inner body"}]}]
        assert "sibling body" not in json.dumps(result)


def test_text_ids_root_anchor_and_external_locators_are_distinct():
    truth = {
        "truth_id": "TRUTH-ROOT",
        "requirements": [{"id": "REQ-A", "title": "SRC-TEXT", "source_refs": ["TRUTH-ROOT", "SRC-A"],
                          "review_refs": ["REVIEW-A"], "change_refs": ["CHG-A"]}],
        "sources": [{"id": "SRC-TEXT"}, {"id": "SRC-A", "secret_refs": ["SECRET-REGISTRY-A"]}],
    }
    result = make_slice(truth, ["REQ-A"], False)
    assert set(record_ids(payload(result))) == {"REQ-A", "SRC-A"}
    assert result["items"]["requirements"][0]["title"] == "SRC-TEXT"
    closure = result["closure"]
    assert closure["status"] == "complete" and not closure["gaps"]
    assert {ref["to_id"] for ref in closure["unverified_external_refs"]} == {
        "REVIEW-A", "CHG-A", "SECRET-REGISTRY-A"}
    truth["sources"][1]["secret_refs"] = ["invalid synthetic locator"]
    result = make_slice(truth, ["REQ-A"], False)
    assert result["closure"]["status"] == "partial"
    assert [gap["reason"] for gap in result["closure"]["gaps"]] == ["invalid_external_locator"]
    assert "invalid synthetic locator" not in json.dumps(result)


def test_a_missing_optional_root_cannot_resolve_an_internal_reference():
    truth = {"decisions": [{"id": "DEC-A", "supersedes": "UNKNOWN"}]}
    result = make_slice(truth, ["DEC-A"], False)
    assert result["closure"]["status"] == "partial"
    assert result["closure"]["emitted_internal_refs_resolved"] is False
    assert [gap["reason"] for gap in result["closure"]["gaps"]] == ["missing_source"]


def test_malformed_reference_value_is_not_a_record_and_keeps_valid_neighbors():
    truth = {
        "requirements": [{"id": "REQ-A", "source_refs": [
            {"id": "SRC-NOT-A-RECORD", "note": "invalid value"}, "SRC-VALID"]}],
        "sources": [{"id": "SRC-VALID"}],
    }
    result = make_slice(truth, ["REQ-A"], False)
    assert result["items"]["requirements"][0]["source_refs"] == ["SRC-VALID"]
    assert set(record_ids(payload(result))) == {"REQ-A", "SRC-VALID"}
    closure = result["closure"]
    assert closure["status"] == "partial" and closure["emitted_internal_refs_resolved"] is True
    assert [(gap["reason"], gap["source"]) for gap in closure["gaps"]] == [
        ("malformed_reference", "source_refs")]
    assert "invalid value" not in json.dumps(result)
    with pytest.raises(ValueError):
        make_slice(truth, ["SRC-NOT-A-RECORD"], False)


def run(script, *args):
    return subprocess.run([sys.executable, "-B", str(SCRIPTS / script), *map(str, args)],
                          capture_output=True, encoding="utf-8", errors="replace")


def write_scoped_state(truth_path, state_path, allowed_ids, denied_ids=()):
    creation = run("manage_execution_state.py", "create", "--truth", truth_path,
                   "--config", ROOT / "examples/spec.config.example.yaml", "--output", state_path)
    assert creation.returncode == 0, creation.stdout + creation.stderr
    state = yaml.safe_load(state_path.read_bytes())
    state["access_scope"]["allowed_ids"] = list(allowed_ids)
    state["access_scope"]["denied_ids"] = list(denied_ids)
    state["state_hash"] = object_hash(state, "state_hash")
    state_path.write_text(yaml.safe_dump(state), encoding="utf-8")
    return state["state_hash"]


def test_cli_scope_hides_whether_an_unreadable_target_exists(publishing, tmp_path):
    decisions = publishing["decisions"]
    seed = decisions[0]["id"]
    target = "DEC-HIDDEN-FIXTURE"
    hidden = {**decisions[0], "id": target}
    decisions[0]["supersedes"] = target
    output = tmp_path / "slice.yaml"
    state = tmp_path / "state.yaml"
    truth_path = tmp_path / "truth.yaml"
    observations = []
    for exists in (False, True):
        if exists:
            # The authorized row's original array index changes too.
            decisions.insert(0, hidden)
        truth_path.write_text(yaml.safe_dump(publishing), encoding="utf8")
        checkpoint_hash = write_scoped_state(truth_path, state, [seed])
        query = run("ai_delivery_spec_cli.py", "query-truth", "--truth", truth_path, "--id", seed,
                    "--execution-state", state, "--include-reverse", "--output", output)
        assert query.returncode == 0, query.stdout + query.stderr
        assert "PARTIAL" in query.stdout
        document = yaml.safe_load(output.read_bytes())
        assert document.pop("execution_state_hash") == checkpoint_hash
        assert target not in json.dumps(document) + query.stdout + query.stderr
        assert {gap["reason"] for gap in document["closure"]["gaps"]} == {"outside_scope"}
        observations.append((document, query.stdout, query.stderr))
    assert observations[0] == observations[1]

    decisions.remove(hidden)
    allowed = make_slice(publishing, [seed], False, {seed, target})
    assert [(gap["reason"], gap["to_id"]) for gap in allowed["closure"]["gaps"]
            if gap["source"] == "supersedes"] == [("missing_source", target)]


@pytest.mark.parametrize("encoding", ["cp1252", "gbk"])
def test_standalone_query_utf8_help_and_error(monkeypatch, tmp_path, encoding):
    monkeypatch.setenv("PYTHONIOENCODING", encoding)
    script = "query_product_truth.py"
    help_text = run(script, "--help")
    assert help_text.returncode == 0
    assert "退出码" in help_text.stdout and "closure.gaps" in help_text.stdout
    output = tmp_path / "切片.yaml"
    missing = run(script, "--truth", tmp_path / "未提供.yaml", "--id", "R1", "--output", output)
    assert missing.returncode == 2 and "未提供.yaml" in missing.stderr
    assert not output.exists()


def test_standalone_query_reports_written_slice_under_legacy_encoding(monkeypatch, publishing, tmp_path):
    monkeypatch.setenv("PYTHONIOENCODING", "cp1252")
    output = tmp_path / "切片.yaml"
    seed = publishing["requirements"][0]["id"]
    result = run("query_product_truth.py", "--truth", PUBLISHING, "--id", seed, "--output", output)
    assert result.returncode == 0 and "切片.yaml" in result.stdout
    assert yaml.safe_load(output.read_bytes())["closure"]["status"] == "complete"


def test_cli_distinguishes_a_missing_source_from_a_scope_cut(publishing, tmp_path):
    seed = publishing["requirements"][0]["id"]
    restricted_target = publishing["requirements"][0]["source_refs"][0]
    public_cli = "ai_delivery_spec_cli.py"
    for entry in [(public_cli, "query-truth"), ("query_product_truth.py",)]:
        help_text = run(*entry, "--help")
        assert help_text.returncode == 0
        assert all(term in help_text.stdout for term in ("0", "partial", "closure.status", "closure.gaps"))
    full = tmp_path / "full.yaml"
    complete = run(public_cli, "query-truth", "--truth", PUBLISHING, "--id", seed, "--output", full)
    assert complete.returncode == 0 and "PASS" in complete.stdout
    closure = yaml.safe_load(full.read_bytes())["closure"]
    assert closure["status"] == "complete" and not closure["gaps"]
    scoped_state = tmp_path / "state.yaml"
    state_hash = write_scoped_state(PUBLISHING, scoped_state, [seed], [restricted_target])
    output = tmp_path / "partial.yaml"
    limited = run(public_cli, "query-truth", "--truth", PUBLISHING, "--id", seed, "--include-reverse",
                  "--execution-state", scoped_state, "--output", output)
    assert limited.returncode == 0 and "PARTIAL" in limited.stdout, limited.stdout + limited.stderr
    assert "closure.status" in limited.stdout and "closure.gaps" in limited.stdout
    assert restricted_target not in limited.stdout + limited.stderr
    result = yaml.safe_load(output.read_bytes())
    assert set(record_ids(payload(result))) == {seed}
    assert result["execution_state_hash"] == state_hash
    assert result["closure"]["status"] == "partial"
    assert result["closure"]["emitted_internal_refs_resolved"] is True
    assert {gap["reason"] for gap in result["closure"]["gaps"]} == {"outside_scope"}

    missing = "SRC-MISSING-FROM-SOURCE"
    publishing["requirements"][0]["source_refs"].append(missing)
    truth_path = tmp_path / "working-copy.yaml"
    truth_path.write_text(yaml.safe_dump(publishing), encoding="utf-8")
    unconstrained = run(public_cli, "query-truth", "--truth", truth_path, "--id", seed, "--output", output)
    assert unconstrained.returncode == 0, unconstrained.stdout + unconstrained.stderr
    assert "PARTIAL" in unconstrained.stdout
    result = yaml.safe_load(output.read_bytes())
    assert result["closure"]["status"] == "partial"
    assert result["closure"]["emitted_internal_refs_resolved"] is False
    gaps = result["closure"]["gaps"]
    assert [(gap["reason"], gap["from_id"], gap["to_id"], gap["source"]) for gap in gaps] == [
        ("missing_source", seed, missing, "source_refs")]
    assert "source_refs" in gaps[0]["path"]

    denied_output = tmp_path / "unwritten.yaml"
    denied = run(public_cli, "query-truth", "--truth", PUBLISHING, "--id", restricted_target,
                 "--execution-state", scoped_state, "--output", denied_output)
    assert denied.returncode != 0 and not denied_output.exists()
    assert restricted_target not in denied.stdout + denied.stderr
