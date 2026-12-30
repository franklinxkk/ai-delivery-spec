"""Prototype scan must distinguish a declaration, a control, and execution."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
import extract_interaction_ledger as ledger
from quality_gate import Gate

PAGE = '<main data-testid="page-VIEW-ITEM"></main>'
MAP = """
function render(key) {
    return '<button data-action="'+({open:'ACT-OPEN', close:'ACT-CLOSE'})[key]+'">View</button>';
}
const handlers = {'ACT-OPEN':()=>show(), 'ACT-CLOSE':()=>dismiss(), 'ACT-MISSING':()=>run()};
"""


def check(path, html, *, auto=True):
    path.write_text(html, encoding="utf-8")
    g = Gate()
    g.prototype_auto_level = auto
    g.check_prototype(path, "L2")
    return g


def test_scan_facts_are_reused_only_within_one_script(monkeypatch):
    original = ledger._mask_javascript_literals
    calls = []

    def counted(source):
        calls.append(len(source))
        return original(source)

    monkeypatch.setattr(ledger, "_mask_javascript_literals", counted)
    rows = [
        f"function build{i}(){{const 新按钮{i}=document.createElement('button');"
        f"新按钮{i}.dataset.action='ACT-SHOW-{i}';}}"
        for i in range(80)
    ]
    text = "\n".join(rows)
    safe, risks = ledger.inspect_runtime_action_assignments(text)
    assert set(safe) == {f"ACT-SHOW-{i}" for i in range(len(rows))}
    assert not risks
    second = "新按钮1.dataset.action='ACT-SHOW-1';"
    safe, risks = ledger.inspect_runtime_action_assignments(second)
    assert not safe and len(risks) == 1
    assert calls == [len(text), len(second)]


def test_no_masking_real_risks_across_nested_unicode_template_and_comments():
    src = """
const t=`外层 ${ ok ? `内层 ${ {k:"}", v:/[}/]/}.k }` : "}'"}`;
// x.dataset.action='ACT-PHANTOM';
const sample="q.dataset.action='ACT-EXAMPLE';";
function draw(){
    let n$=document.createElement("button");
    n$.dataset.action='ACT-SAFE';
    try { show(n$) } catch(n$) { n$.dataset.action='ACT-CATCH'; }
    n$=document.querySelector('button');
    n$.dataset.action='ACT-OLD';
}
"""
    safe, risks = ledger.inspect_runtime_action_assignments(src)
    assert safe == ["ACT-SAFE"]
    assert len(risks) == 2 and "ACT-CATCH" in risks[0] and "ACT-OLD" in risks[1]


def test_gate_and_ledger_identify_mapping_without_simulating_a_click(tmp_path, monkeypatch):
    path = tmp_path / "page.html"
    gate = check(path, PAGE + "\n<script>" + MAP + "</script>")
    candidates = gate.metrics["prototype_scope_by_path"][str(path)]["unverified_action_maps"]
    assert [(item["value"], item["line"], item["dom_verified"]) for item in candidates] == [
        ("ACT-CLOSE", 4, False), ("ACT-OPEN", 4, False)
    ]
    assert {item.ref for item in gate.findings if item.code == "PROTO-DYNAMIC-DECLARATIONS"
            and item.severity == "GAP"} == {"ACT-OPEN", "ACT-CLOSE"}
    assert {item.ref for item in gate.findings if item.code == "PROTO-ORPHAN-HANDLER"
            and item.severity == "BLOCK"} == {"ACT-MISSING"}
    output = tmp_path / "ledger.json"
    monkeypatch.setattr(sys, "argv", ["ledger", "--input", str(path), "--output", str(output)])
    assert ledger.main() == 0
    data = json.loads(output.read_text(encoding="utf-8"))
    assert data["dynamicDeclarations"]["data-action"] == candidates
    assert data["orphanHandlerActions"] == ["ACT-MISSING"]
    assert not data["dynamicAnchorActions"]


def test_only_live_script_expression_is_an_action_map(tmp_path):
    html = (PAGE + "<script>/*" + MAP + "*/\nconst handlers={'ACT-OPEN':()=>show()};</script>"
            + "<template><script>" + MAP + "</script></template>"
            + '<script type="application/json">' + MAP + "</script>")
    gate = check(tmp_path / "page.html", html)
    assert [x.ref for x in gate.findings if x.code == "PROTO-ORPHAN-HANDLER"] == ["ACT-OPEN"]


def test_external_actions_keep_locations_and_do_not_borrow_freshness(tmp_path):
    p, js = tmp_path / "page.html", tmp_path / "operations.js"
    js.write_text("el.dataset.action='ACT-OLD';" + MAP, encoding="utf-8")
    html = PAGE + """<script>const el = document.createElement("button")</script>
<script src="operations.js"></script><a href="detail.html#row">Detail</a>"""
    gate = check(p, html)
    scope = gate.metrics["prototype_scope_by_path"][str(p)]
    assert scope["local_dependencies_read"] == [str(js.resolve())]
    assert scope["linked_pages_not_followed"] == ["detail.html"]
    assert {(item["source"], item["line"]) for item in scope["unverified_action_maps"]} == {(str(js.resolve()), 3)}
    assert any(x.code == "PROTO-RUNTIME-ACTION-RETROFIT" and "ACT-OLD" in x.ref for x in gate.findings)


@pytest.mark.parametrize("js, controls, auto, forwarded", [
    ('location.replace("real.html");', "", True, True),
    ('window.location.assign("real.html");', "", True, True),
    ('location.replace("real.html");', "", False, False),
    ('location.replace("real.html");', "<button>Go</button>", True, False),
    ('location.replace("other.html");', "", True, False),
    ('/*\nlocation.replace("real.html");\n*/', "", True, False),
    ('function later(){\nlocation.replace("real.html");}', "", True, False),
])
def test_forwarding_entry_does_not_clear_page_checks(tmp_path, js, controls, auto, forwarded):
    p = tmp_path / "entry.html"
    html = '<a href="real.html">Continue</a>' + controls + "<script>" + js + "</script>"
    g = check(p, html, auto=auto)
    assert any(f.code == "PROTO-FORWARDED-PAGE-UNCHECKED" and f.severity == "GAP"
               and f.ref == "real.html" for f in g.findings) == forwarded
    assert any(f.code == "PROTO-NO-PAGE-ANCHOR" and f.severity == "BLOCK"
               for f in g.findings) != forwarded
