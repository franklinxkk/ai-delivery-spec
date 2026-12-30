"""Check the actual node, event, and visible result together."""
from pathlib import Path
import sys
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
from extract_interaction_ledger import _id_bound_actions
from quality_gate import Gate

FIELD = '<input type="checkbox" data-field="A" data-action="ACT-X">'
JS = """document.querySelector('[data-field="A"]').addEventListener('change', () => { update(); });"""
INLINE = '<input data-action="ACT-X" onchange="this.nextSibling.textContent=this.checked ? 1 : 0">'


@pytest.mark.parametrize("html,js,found", [
    (FIELD, JS, True),
    (FIELD, JS.replace('change','cancel'), False),
    (INLINE.replace("onchange", "oncancel"), "", False),
    (FIELD.replace('checkbox','file'), JS.replace('change','cancel'), True),
    ('<dialog data-action="ACT-X" oncancel="save()"></dialog>', '', True),
    (FIELD, """const f=document.querySelector("[data-field='A']"); f.oninput = () => { save(); };""", True),
    (FIELD, JS.replace('"A"', '"a"'), False),
    ('<i data-field="A"></i>'+FIELD, JS, False),
    (FIELD+'<i data-field="A"></i>', JS, False),
    (FIELD, JS.replace("update();", "/* save() */"), False),
    (FIELD, JS.replace('change','submit'), False),
    (FIELD, JS.replace('[data-field="A"]','[data-field="A"], div'), False),
    (FIELD, JS.replace('field=', 'field^='), False),
    (FIELD, '//' + JS, False),
    ('<template>'+FIELD+'</template>', JS, False),
    (INLINE, '', True),
    ('<input data-action="ACT-X" onchange="update(&quot;abc&quot;)">', '', True),
    ('<input data-action="ACT-X" onchange=""><input onchange="update()">', '', False),
    ('<input data-action="ACT-X" onchange="/* update() */ return;">', '', False),
    ('<input data-action="ACT-X" onchange="&quot;update()&quot;">', '', False),
    ('<input data-action="ACT-X" onchange="update">', '', False),
    ('<button data-action="ACT-X" onchange="update()">x</button>', '', False),
    ('<button data-action="ACT-X" onclick="/* update() */">x</button>', '', False),
    ('<button data-action="ACT-X" title="onclick=update()">x</button>', '', False),
    ('<button data-action="ACT-X" onclick="return update()">x</button>', '', True),
])
def test_bindings(tmp_path, html, js, found):
    assert ("ACT-X" in _id_bound_actions(html, js)) is found
    page = tmp_path / "prototype.html"
    page.write_text(html + '<script>' + js + '</script>', encoding='utf8')
    gate = Gate()
    gate.check_prototype(page, "L2")
    assert any(v.code == "PROTO-UNHANDLED-ACTION" for v in gate.findings) != found
    if html == INLINE:
        assert not any(v.code == "PROTO-NO-VISIBLE-RESULT" for v in gate.findings)


def test_strict_profile_still_rejects_inline(tmp_path):
    page = tmp_path / "handoff.html"
    page.write_text(INLINE, encoding='utf8')
    gate = Gate()
    gate.check_prototype(page, "L3")
    assert any(v.code == "PROTO-INLINE-HANDLER" for v in gate.findings)



@pytest.mark.parametrize("tail,broken", [("return false", False), ("this.checked = ;", True)])
def test_inline_syntax_as_function_body(tmp_path, tail, broken):
    import shutil
    if not shutil.which("node"):
        pytest.skip("needs Node.js")
    page = tmp_path / "click.html"
    page.write_text(f"""<button data-action="ACT-X" onclick="this.textContent=1;{tail}">x</button>""", encoding="utf8")
    gate = Gate()
    gate.check_prototype(page, "L2")
    assert any(v.code == "PROTO-JS-SYNTAX" for v in gate.findings) == broken
