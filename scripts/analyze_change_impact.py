#!/usr/bin/env python3
"""Bounded dependency candidates. Graph reachability is never change authorization."""
from __future__ import annotations

import argparse
from collections import defaultdict, deque
from pathlib import Path
from typing import Any
import yaml
from change_package_contract import ChangeContractError, extract_seed_refs, load_yaml_mapping
from cli_support import output_conflicts
from truth_references import Reference, ReferenceErrorLocation, iter_records, iter_references


def nonempty_string(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def check_input_bounds(document: dict) -> None:
    ancestors: set[int] = set()
    visits = 0

    def walk(value: Any):
        nonlocal visits
        if not isinstance(value, (dict, list)):
            return
        if id(value) in ancestors:
            raise ChangeContractError("dependency input contains a recursive container")
        visits += 1
        if visits > 100_000:
            raise ChangeContractError("dependency input exceeds 100000 containers; query a smaller slice")
        ancestors.add(id(value))
        children = value.values() if isinstance(value, dict) else value
        for child in children:
            walk(child)
        ancestors.remove(id(value))

    walk(document)


def ledger_references(document: dict, key: str):
    rows = document.get(key, [])
    if not isinstance(rows, list):
        raise ChangeContractError(key + " must be an array")
    for index, row in enumerate(rows):
        if (not isinstance(row, dict) or "from_id" not in row
                or (row["from_id"] is not None and not nonempty_string(row["from_id"]))
                or not all(nonempty_string(row.get(k)) for k in ("source", "path"))
                or not isinstance(row.get("to_id"), str)):
            raise ChangeContractError(f"{key}[{index}] needs from_id, source, to_id and path")
        yield Reference(row["from_id"], row["source"], row["to_id"], row["path"])


def _dependencies(document: dict[str, Any]):
    graph: dict[str, set[str]] = defaultdict(set)
    links: dict[tuple[str, str], list[str]] = defaultdict(list)
    check_input_bounds(document)
    ids = {record.id for record in iter_records(document)}
    edges = document.get("edges", [])
    if not isinstance(edges, list):
        raise ChangeContractError("edges must be an array")

    def connect(left: str, right: str, location: str):
        graph[left].add(right)
        graph[right].add(left)
        links[tuple(sorted((left, right)))].append(location)

    for i, edge in enumerate(edges):
        if not isinstance(edge, dict) or not all(nonempty_string(edge.get(k)) for k in ("from_id", "to_id")):
            raise ChangeContractError(f"edges[{i}] needs non-empty from_id/to_id")
        left, right = edge["from_id"], edge["to_id"]
        ids.update((left, right))
        connect(left, right, f"$.edges[{i}]")
    for name in ("forward_index", "reverse_index"):
        index = document.get(name, {})
        if not isinstance(index, dict):
            raise ChangeContractError(name + " must be an object")
        for owner, refs in index.items():
            if not nonempty_string(owner) or not isinstance(refs, list) or not all(map(nonempty_string, refs)):
                raise ChangeContractError(name + " needs string IDs and string arrays")
            ids.add(owner)
            for ref in refs:
                ids.add(ref)
                connect(owner, ref, f"$.{name}.{owner}")
    for item_id in ids:
        graph.setdefault(item_id, set())
    unresolved = []
    external = []

    def diagnostic(ref: Reference):
        return {"owner": ref.owner, "ref": ref.record()["to_id"], "source": ref.field, "location": f"$.{ref.path}"}

    truth = document
    if any(key in document for key in ("ledger_id", "edges", "forward_index", "reverse_index")):
        # Ledger diagnostics are located records, not Product Truth reference arrays.
        for ref in ledger_references(document, "unresolved_refs"):
            unresolved.append(diagnostic(ref))
        for ref in ledger_references(document, "unverified_external_refs"):
            if not ref.external or not ref.valid_locator:
                unresolved.append(diagnostic(ref))
            else:
                external.append(diagnostic(ref))
        ledger_keys = {"edges", "forward_index", "reverse_index", "unresolved_refs", "unverified_external_refs"}
        truth = {key: value for key, value in document.items() if key not in ledger_keys}

    def reject_shape(error: ReferenceErrorLocation):
        raise ChangeContractError(f"$.{error.path} must contain non-empty string references")

    root = truth.get("truth_id")
    if "truth_id" in truth:
        if not nonempty_string(root):
            raise ChangeContractError("truth_id must be a non-empty string")
        ids.add(root)
    for ref in iter_references(truth, root, on_error=reject_shape):
        if ref.external and ref.valid_locator:
            external.append(diagnostic(ref))
        elif ref.external or ref.owner is None or ref.target not in ids:
            unresolved.append(diagnostic(ref))
        else:
            connect(ref.owner, ref.target, f"$.{ref.path}")
    # A root owner can appear only in diagnostics, without any resolved edges.
    for records in (unresolved, external):
        for record in records:
            if record["owner"] is not None:
                graph.setdefault(record["owner"], set())
    return dict(graph), dict(links), unresolved, external


def dependency_graph(document: dict[str, Any]) -> tuple[dict[str, set[str]], dict, list[dict]]:
    graph, links, unresolved, _ = _dependencies(document)
    return graph, links, unresolved


def graph_from_truth(document: dict[str, Any]) -> dict[str, set[str]]:
    """Compatibility API for callers that only need adjacency."""
    return dependency_graph(document)[0]


def analyze(truth: dict, change: dict, max_depth: int = 4) -> dict:
    if not 0 <= max_depth <= 100:
        raise ChangeContractError("max-depth must be between 0 and 100")
    seeds = extract_seed_refs(change)
    graph, links, unresolved, external = _dependencies(truth)
    missing = sorted(set(seeds) - set(graph))
    parents: dict[str, str | None] = {seed: None for seed in seeds if seed in graph}
    distances = {seed: 0 for seed in parents}
    queue = deque(parents)
    while queue:
        current = queue.popleft()
        if distances[current] >= max_depth:
            continue
        for neighbor in sorted(graph[current]):
            if neighbor not in parents:
                parents[neighbor] = current
                distances[neighbor] = distances[current] + 1
                queue.append(neighbor)
    boundary = sorted(ref for ref in parents if any(n not in parents for n in graph[ref]))
    affected = []
    for ref in sorted(parents, key=lambda r: (distances[r], r)):
        path, cursor = [ref], ref
        while parents[cursor] is not None:
            cursor = parents[cursor]
            path.append(cursor)
        path.reverse()
        affected.append({
            "ref": ref, "category": ref.split("-", 1)[0], "distance": distances[ref],
            "impact": "seed" if not distances[ref] else "direct" if distances[ref] == 1 else "transitive",
            "status": "candidate", "dependency_path": path,
            "edge_sources": [links[tuple(sorted(pair))] for pair in zip(path, path[1:])],
            "reason": "Reachable through declared references; verify actual consumption before including in approved scope",
        })
    relevant_unresolved = [item for item in unresolved if item["owner"] in parents]
    actual_version = truth.get("baseline_version")
    requested_version = change.get("baseline_version")
    version_match = None if actual_version is None or requested_version is None else str(actual_version) == str(requested_version)
    return {
        "schema_version": "5.5.0", "change_id": change.get("change_id"),
        "baseline_version": change.get("baseline_version"), "seed_refs": seeds,
        "input_baselines": {"truth": actual_version, "change": requested_version, "match": version_match},
        "missing_seed_refs": missing, "affected": affected,
        "coverage": {"max_depth": max_depth, "depth_truncated": bool(boundary),
                     "frontier_refs": boundary, "unresolved_refs": relevant_unresolved,
                     "unverified_external_refs": [ref for ref in external if ref["owner"] in parents],
                     "unresolved_outside_slice_count": len(unresolved) - len(relevant_unresolved)},
        "authority": "candidate_only",
        "not_proven": ["complete consumer inventory", "semantic dependency", "change authorization", "implementation or acceptance"],
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--truth", type=Path, required=True)
    parser.add_argument("--change", type=Path, required=True)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--max-depth", type=int, default=4)
    args = parser.parse_args()
    try:
        result = analyze(load_yaml_mapping(args.truth, label="truth/trace ledger"),
                         load_yaml_mapping(args.change, label="change package"), args.max_depth)
        rendered = yaml.safe_dump(result, allow_unicode=True, sort_keys=False)
        if args.output:
            if output_conflicts(args.output, args.truth, args.change):
                raise ChangeContractError("choose an output file separate from the truth and change inputs")
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.write_text(rendered, encoding="utf-8", newline="\n")
            print(f"WROTE: {len(result['affected'])} dependency candidates to {args.output}; not an approved impact list")
        else:
            print(rendered, end="")
    except (ChangeContractError, OSError, UnicodeError, RecursionError) as exc:
        print(f"FAIL: {exc}")
        return 2
    return 1 if result["missing_seed_refs"] or result["coverage"]["depth_truncated"] or result["coverage"]["unresolved_refs"] or result["input_baselines"]["match"] is False else 0


if __name__ == "__main__":
    import sys
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    raise SystemExit(main())
