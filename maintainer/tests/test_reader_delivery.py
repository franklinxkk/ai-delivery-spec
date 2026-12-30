"""Cases distinguish stable definitions, bindings and actual user outcomes."""
from pathlib import Path
import sys
import pytest

S = Path(__file__).resolve().parents[2] / "scripts"
sys.path.insert(0, str(S))
from validators.validate_prd_semantics import check_duplicate_stable_id_definitions
from extract_interaction_ledger import _id_bound_actions
from quality_gate import Gate


def dup(*tables):
    text = ""
    for title, header, *rows in tables:
        text += f"## {title}\n\n|{header}|\n|" + "---|" * (1 + header.count("|")) + "\n"
        text += "".join(f"|{r}|\n" for r in rows) + "\n"
    return bool(check_duplicate_stable_id_definitions(text))


def test_objects_and_scopes():
    api = ["接口定义", "API ID|方法|路径", "API-READ|GET|/list"]
    grant = ["权限", "角色|API ID|操作", "客服|API-READ|允许", "实习|API-READ|拒绝"]
    assert not dup(api, grant)
    assert not dup(api, ["权限映射", *grant[1:]])
    assert dup(api, [*grant, "实习|API-READ|允许"])
    assert dup(api, ["接口映射", "API ID|方法|路径", "API-READ|DELETE|/list"])
    assert dup(api, api)
    assert not dup(["问题", "ID|问题|状态", "UNK-1|范围|closed"],
                   ["决定", "ID|问题|结论", "UNK-1|范围|甲"])
    assert dup(["决定", "ID|问题|结论", "UNK-1|范围|甲", "UNK-1|范围|乙"])


NODE = '<main data-view="order"><button id="go" data-action="open">打开</button></main>'
LISTEN = """document.querySelector('#go').addEventListener('click', show);"""
FUNC = "function show(){document.body.dataset.state='open';}"


@pytest.mark.parametrize("html,js,ok", [
    (NODE, FUNC + LISTEN, True),
    (NODE, FUNC + LISTEN.replace("querySelector('#go')", "getElementById('go')"), True),
    (NODE, FUNC + LISTEN.replace('#go', '#other'), False),
    (NODE, FUNC + LISTEN.replace('#go', '.go'), False),
    (NODE + '<div id="go"></div>', FUNC + LISTEN, False),
    (NODE, FUNC + '//' + LISTEN, False),
    (NODE, FUNC + '`' + LISTEN + '`', False),
    (NODE, LISTEN, False),
    (NODE, 'function show(){}' + LISTEN, False),
    ('<template>' + NODE + '</template>', FUNC + LISTEN, False),
])
def test_direct(html, js, ok):
    assert bool(_id_bound_actions(html, js)) == ok


TOGGLE = '<input type="checkbox" id="req" data-action="ACT-TOGGLE"><i id="other"></i>'
REF = "const el = document.getElementById('req');"
ON = "el.addEventListener('change', () => { update(); });"


@pytest.mark.parametrize("js", [
    REF + ON,
    "const el = document.querySelector('#req')\n" + ON,
    "function init(){" + REF + ON + "}init();",
    REF + "el.onchange=show;" + FUNC,
    REF + "const show=()=>update();" + "el.addEventListener('change',show);",
    "const el=document.getElementById('other');{" + REF + ON + "}",
])
def test_local_dom_reference(js):
    assert _id_bound_actions(TOGGLE, js) == {"ACT-TOGGLE"}


@pytest.mark.parametrize("js", [
    REF, ON, ON + REF, [REF, ON], "{" + REF + "}" + ON,
    REF.replace("req", "other") + ON, REF.replace("const", "let") + ON,
    REF + "el=other;" + ON, REF + "el.onchange=null;",
    REF[:-1] + " || fallback;" + ON, REF[:-1] + ".parentNode;" + ON,
    "const el = document.querySelector('.req');" + ON,
    REF + "const demo = '" + ON.replace("'", '"') + "';",
    "/* " + REF + " */" + ON, REF + "//" + ON, REF + "other." + ON,
    REF + "function f(el){" + ON + "}", REF + "const f=(el)=>" + ON,
    (REF + "const f=el=>" + ON).replace("el", "$"),
    "function f(document){" + ON.replace("el.", "document.querySelector('#req').") + "}",
    REF + "{const el = other;" + ON + "}",
    "function f(document){" + REF + ON + "}", "const document=fake;" + REF + ON,
    REF + ON.replace("update();", "/* empty */;"), REF + ON.replace("update();", "return;"),
    REF + ON.replace("change", "submit"), REF + "el.onchange=missing;",
    REF + "function f(){" + FUNC + "}el.onchange=show;",
    FUNC + "function f(show){" + REF + "el.onchange=show;}",
    REF + "el.onchange=show;const show=()=>update();",
    "for (" + REF + " false;){}" + ON,
])
def test_uncertain_local_references_do_not_clear_actions(js):
    assert not _id_bound_actions(TOGGLE, js)


def test_gate_and_ledger_do_not_borrow_a_module_local(tmp_path):
    f = tmp_path / "bound.html"
    for scripts, bound in [([REF + ON], True), ([REF, ON], False)]:
        f.write_text(TOGGLE + "".join(f'<script type="module">{s}</script>' for s in scripts), encoding="utf8")
        g = Gate()
        g.check_prototype(f, "L2")
        assert any(v.code == "PROTO-UNHANDLED-ACTION" for v in g.findings) != bound
        assert bool(_id_bound_actions(TOGGLE, scripts)) == bound


def test_exploration_is_not_handoff(tmp_path):
    f = tmp_path/'native.html'
    f.write_text(NODE+'<script>'+FUNC+LISTEN+'</script>', encoding="utf8")
    for preview in [True, False]:
        g = Gate()
        g.standalone_preview = preview
        g.check_prototype(f, "L2")
        hits = {v.code:v.severity for v in g.findings}
        assert "PROTO-UNHANDLED-ACTION" not in hits
        assert hits['PROTO-NO-PAGE-ANCHOR'] == hits['PROTO-UNSTABLE-ACTION'] == ('GAP' if preview else 'BLOCK')
    f.write_text(NODE, encoding='utf8')
    g = Gate()
    g.standalone_preview = True
    g.check_prototype(f, 'L2')
    assert any(v.code == 'PROTO-UNHANDLED-ACTION' and v.severity == 'BLOCK' for v in g.findings)


def test_document(tmp_path):
    pytest.importorskip('docx')
    image = pytest.importorskip('PIL.Image')
    from render_prd import compose
    p = tmp_path/'读 我.md'
    image.new('RGB',(360,180)).save(tmp_path/'sample.png')
    p.write_text('---\nartifact: prd\n---\n# 入库\n![复核数量](sample.png)\n|日期|数量|\n|---|---|\n|周一|0|\n',encoding='utf8')
    doc=compose(p)
    assert doc.paragraphs[0].text == '入库'
    assert doc.tables[0].rows[1].cells[1].text == '0'
    assert doc.tables[0].rows[0]._tr.xpath('.//w:tblHeader')
    assert len(doc.inline_shapes)==1 and doc.paragraphs[-1].text == '复核数量'
    for bad in ('![图](missing.png)','![图](../sample.png)','|A|B|\n|---|---|\n|漏列|','```json\n[1]'):
        p.write_text(bad,encoding='utf8')
        with pytest.raises(ValueError):
            compose(p)

@pytest.mark.parametrize("suffix,expected,actual,state", [
    ("csv", "A1\nA2\nA3", "A1\nA2", "different"),
    ("csv", "A1\r\nA2", "A1\nA2\n", "equal"),
    ("csv", "A1\nA2", "A2\nA1", "different"),
    ("csv", "A1\nA2", "A1\nA1", "different"),
    ("csv", "", "", "not_checked"),
    ("json", '{"a":1,"b":false}', '{"b":false,"a":1.0}', "equal"),
    ("json", '[true]', '[1]', "different"),
    ("json", '[false]', '[0]', "different"),
    ("json", '[null]', '[0]', "different"),
    ("json", '[1.000000000000001]', '[1.0000000000000009]', "different"),
    ("json", '[1]', '[NaN]', "not_checked"),
    ("json", '{"a":1}', '{"a":0,"a":1}', "not_checked"),
    ("json", '{"x":[2,3]}', '{"x":[2]}', "different"),
    ("txt", "1", "1", "not_checked"),
])
def test_pair(tmp_path, suffix, expected, actual, state):
    from quality_gate import compare_result
    e = tmp_path / ('expected.'+suffix)
    a = tmp_path / ('observed.'+suffix)
    e.write_bytes(expected.encode('utf8'))
    a.write_bytes(actual.encode('utf8'))
    g = Gate()
    compare_result(g,e,a)
    assert g.metrics['result_comparison']['outcome'] == state
    assert any(f.severity=='BLOCK' for f in g.findings) == (state!='equal')


def test_cannot_compare_observation_with_itself_or_missing(tmp_path):
    from quality_gate import compare_result
    p=tmp_path/'same.csv'
    p.write_text('one',encoding='utf8')
    for f in (p,tmp_path/'missing.csv'):
        g=Gate()
        compare_result(g,p,f)
        assert any(x.code=='RESULT-INPUT' and x.severity=='BLOCK' for x in g.findings)



def test_word_template_from_actual_cli_and_authored_document(tmp_path):
    pytest.importorskip("docx")
    pytest.importorskip("PIL")
    from render_prd import compose
    import subprocess

    project = tmp_path / "新 项目"
    project.mkdir()
    cli = S / "ai_delivery_spec_cli.py"
    subprocess.run([sys.executable, str(cli), "init-prd", "--project", str(project)],
                   cwd=project, check=True, capture_output=True)
    copy = project / "PRD.md"
    g = Gate()
    g.check_prd(copy, stage="baseline")
    assert any(f.code == "SPEC-EMPTY" for f in g.findings)

    # Both the human copy and the package master must yield the same editable rows.
    official = S.parent / "references/templates/unified-requirement-prd-template.md"
    raw = copy.read_text(encoding="utf-8")
    copy.write_text(raw + "\n<!-- private draft comment -->\n", encoding="utf-8")
    def snapshot(path):
        d = compose(path, template=True)
        prose = [p.text for p in d.paragraphs]
        values = [[[c.text for c in row.cells] for row in t.rows] for t in d.tables]
        assert len(d.tables) > 1 and not any("<!--" in x or "private draft" in x for x in prose)
        assert "控件" in str(values)
        return prose, values
    assert snapshot(copy) == snapshot(official)
    with pytest.raises(ValueError):
        compose(copy)
    draft = project / "交付.md"
    draft.write_text("# 报名\n## 材料\n| 材料 | 缺少时如何继续 |\n|---|---|\n| 照片 | 保留姓名 |\n", encoding="utf8")
    doc = compose(draft)
    assert doc.tables[0].rows[1].cells[1].text == "保留姓名"
    assert not any("填写说明" in p.text for p in doc.paragraphs)

def test_concrete_action_heading_locates_content_without_renaming():
    from requirement_contract import prose_content_locations
    assert prose_content_locations("## 保存后怎么重开\n在列表选择刚保存的票，显示原数量。")["behavior"]
    assert not prose_content_locations("## 提交后去哪\n## 版本\n旧稿。").get("behavior")
    assert not prose_content_locations("## 保存期限\n原件保管两年。").get("behavior")


def test_empty_control_is_not_a_missing_numeric_definition():
    from scan_requirement_ambiguity import inspect_content

    def flagged(text):
        return any(f["kind"] == "null-meaning" for f in inspect_content(text)["findings"])

    assert not flagged("清除有值字段只触发一次值变化，原本为空时不触发。")
    assert flagged("允许金额字段为空。")
    assert flagged("金额字段，允许为空。")
    assert flagged("清除有值字段只触发一次值变化，未采集按0。")


def test_empty_control_event_preserves_unresolved_amount_in_same_paragraph():
    from scan_requirement_ambiguity import inspect_content
    def flagged(text):
        return any(f["kind"] == "null-meaning" for f in inspect_content(text)["findings"])
    event = "清空有值的字段只触发一次，字段原本为空时不触发。"
    assert not flagged(event)
    assert flagged(event + "金额字段允许为空。")
    assert flagged("金额字段可空。" + event)
    assert flagged(event + "未采集按0。")
    assert flagged("金额字段为空时按0。")


def test_worksheet_legacy_overlay_replaces_existing_heading():
    from ai_delivery_spec_cli import merge_markdown_template
    master = (S.parent / "references/templates/unified-requirement-prd-template.md").read_text(encoding="utf8")
    overlay = "<!-- extends: unified-requirement-prd-template.md -->\n## 目标、范围和主链\n旧版团队内容\n"
    result = merge_markdown_template(master, overlay)
    assert "## 需求概述" not in result and result.count("旧版团队内容") == 1
    assert "## 通用规则" in result and "## 跨模块验收" in result


def test_pair_of_ui_images_is_editable_and_each_origin_is_checked(tmp_path):
    pytest.importorskip("docx")
    Image = pytest.importorskip("PIL.Image")
    from render_prd import compose
    project = tmp_path / "中文 项目"
    project.mkdir()
    f = project / "稿.md"
    for path, color in ((project / "初始.png", "white"), (project / "修改.png", "black"), (tmp_path / "越界.png", "red")):
        Image.new("RGB", (40, 25), color).save(path)
    def run(second):
        f.write_text("# 选项\n![单选](初始.png) ![多选](" + second + ")", encoding="utf8")
        return compose(f)
    d = run("修改.png")
    assert len(d.inline_shapes) == 2
    assert [c.text.strip() for c in d.tables[0].rows[0].cells] == ["单选", "多选"]
    assert "NUMPAGES" in d.sections[0].footer._element.xml
    with pytest.raises(ValueError):
        run("../越界.png")
    with pytest.raises(ValueError):
        run("修改.png) ![多余](初始.png")
    compact = run('修改.png "1cm"')
    assert compact.inline_shapes[1].width.cm == pytest.approx(1)
    with pytest.raises(ValueError):
        run('修改.png "0cm"')
    with pytest.raises(ValueError):
        run('../越界.png "1cm"')


def test_number_column_leaves_room_for_explanation(tmp_path):
    pytest.importorskip("docx")
    pytest.importorskip("PIL")
    from render_prd import compose

    f = tmp_path / "配置项.md"
    header = "| 序号 | 配置项 | 设置说明 |\n|---|---|---|\n"
    f.write_text(header + "| 01 | 人数 | 多选时允许设置人数上限 |\n", encoding="utf8")
    table = compose(f).tables[0]
    widths = [c.width.cm for c in table.columns]
    assert widths[0] < widths[1] < widths[2]
    assert sum(widths) == pytest.approx(16.3, abs=.02)
    assert table.cell(1, 0).text == "01"

    f.write_text(header + "| 01～05 | 共用设置 | 沿用上层定义 |\n", encoding="utf8")
    other = compose(f).tables[0]
    assert other.columns[0].width.cm > widths[0]


def test_numbered_acceptance_labels_do_not_collapse_to_chapter():
    from validators.validate_prd_semantics import check_dangling_refs, ID_RE
    assert ID_RE.findall("AC-4.2.13-01 / AC-4.2.13-02. AC-4. AC-OLD_OK") == [
        "AC-4.2.13-01", "AC-4.2.13-02", "AC-4", "AC-OLD_OK"]
    for title in ["### 验收　人员（AC-4.2.13-01）", "场景编号：AC-4.2.13-01"]:
        findings = check_dangling_refs(title + "\n参见 AC-4.2.13-01。\n参见 AC-4.2.13-02。")
        refs = [x.ref for x in findings if x.code == 'PRD-DANGLING-REF']
        assert len(refs) == 1 and "AC-4.2.13-02@" in refs[0]
