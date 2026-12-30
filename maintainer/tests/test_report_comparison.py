import json
from pathlib import Path
import subprocess
import sys

import pytest

BASE = Path(__file__).resolve().parents[2]
CLI = BASE / "scripts/ai_delivery_spec_cli.py"


def invoke(*args, code=0, cwd=BASE):
    p = subprocess.run([sys.executable, "-X", "utf8", "-B", CLI, *args],
                       capture_output=True, encoding="utf-8", cwd=cwd)
    assert p.returncode == code, (p.stdout[:500], p.stderr[:500])
    if code != 2 or p.stdout.startswith("{"):
        return json.loads(p.stdout)


def test_same_display_different_scope(tmp_path):
    old = tmp_path / "口径.md"
    current = tmp_path / "配置.json"
    observed = tmp_path / "读数.json"
    table = "|地区|指标|分母|展示|\n|---|---|---|---|\n|甲|份额|全年新增|48.0%|\n"
    old.write_text("~~~\n" + table + "~~~\n" + table, encoding="utf8")
    data = [{"地区":"甲","指标":"份额","分母":"年末在册","展示":"48.0%"}]
    current.write_text(json.dumps({"sections":{"data":data}}), encoding="utf8")
    observed.write_text(json.dumps(data), encoding="utf8")
    args = ["reconcile",old,current,"--rows-at","/sections/data","--key","指标",
            "--key","地区","--value","展示","--observed",observed]
    assert not invoke(*args)["needs_review"]
    result = invoke(*args, "--value", "分母", code=1)
    assert result["findings"][0]["changes"] == [{"field":"/分母","before":"全年新增","after":"年末在册"}]
    assert result["sources"]["old"]["first_data_line"] == 8
    assert invoke("reconcile",old,"--key","地区") == {"inputs":[{"地区":"甲"}]}
    for bad in (table + "\n" + table, table.replace("全年新增", "年度|新增"), table * 2):
        old.write_text(bad, encoding="utf8")
        invoke(*args, code=2)
    invoke("reconcile", current, "--rows-at", "/sections/error", "--key", "地区", code=2)


def test_declared_static_is_not_implicit_or_handoff(tmp_path):
    doc = tmp_path / "报告.html"
    doc.write_text("<main><p>年度汇总 48%</p></main>", encoding="utf8")
    cmd = ["gate","--profile","prototype","--prototype",doc,"--format","json"]
    assert invoke(*cmd, code=2)["status"] == "BLOCKED"
    args = cmd + ["--static-report","财务签批 §2"]
    out = invoke(*args)
    assert out["metrics"]["static_report"]["source"] == "财务签批 §2"
    assert out["metrics"]["static_report"]["applied"] and out["not_proven"]
    assert "未复算报告数值" in out["assessment"]["label"]
    en = invoke(*args, "--language", "en-US")
    assert "figures and metric definitions were not verified" in en["assessment"]["label"]
    plain = subprocess.run([sys.executable, "-X", "utf8", "-B", CLI, *cmd[:-2],
                            "--static-report", "财务签批 §2"], cwd=BASE,
                           capture_output=True, encoding="utf-8", check=True)
    assert plain.stdout.splitlines()[0] == out["assessment"]["label"]
    invoke(*args,"--level","L3",code=2)
    invoke(*args,"--prototype",doc,code=2)
    doc.write_text('<p style="font-size:9px">率为10%</p>', encoding='utf-8')
    assert any(i["code"] == "PROTO-CSS-UNREADABLE-TYPE-SCALE" for i in invoke(*args, code=2)["findings"])


def test_static_report_local_source(tmp_path):
    folder = tmp_path / "成稿"
    folder.mkdir()
    doc = folder / "月报.html"
    doc.write_text("<main>年度汇总 48%</main>", encoding="utf8")
    cmd = ["gate", "--profile", "prototype", "--prototype", doc, "--format", "json", "--static-report"]
    source = tmp_path / "交付 #1.MD"
    for ref in ("不存在的文件.md", source, folder, "./交付 #1.MD#范围"):
        out = invoke(*cmd, ref, code=2, cwd=tmp_path)
        assert out["status"] == "BLOCKED" and not out["metrics"]["static_report"]["applied"]
        assert any(f["code"] == "GATE-NOT-FILE" and f["ref"] == str(ref) for f in out["findings"])
        assert not any(f["code"] == "PROTO-STATIC-CONFLICT" for f in out["findings"])
    source.write_bytes(b"\xff\xfe")  # Only existence is checked. Do not parse the reference as report input.
    for ref in (source, "./交付 #1.MD#范围", "交付单第1条，仅供阅读", "验收/财务会签 §2.1",
                "https://example.invalid/约定.md"):
        out = invoke(*cmd, ref, cwd=tmp_path)
        assert out["metrics"]["static_report"]["applied"]
        assert out["metrics"]["static_report"]["source"] == str(ref)
        assert str(source) not in out["metrics"]["input_read_counts"]
        assert any("用途依据" in s for s in out["not_proven"])


@pytest.mark.parametrize("control",['<a href="#">导出</a>', '<form></form>', '<div role="button">改</div>',
                                   '<button>改</button>', '<script>run()</script>',
                                   '<p onclick="return false">领取</p>', '<meta http-equiv="refresh" content="0">',
                                   '<p></p>', '<p>&nbsp;</p>', '<p hidden>18</p>', '<noscript>18</noscript>',
                                   '<p style="display:none">18</p>', '<style>.off{display:none}</style><p class="off">18</p>',
                                   '<p>年报</p><video controls></video>'])
def test_static_never_excuses_controls(tmp_path,control):
    doc = tmp_path / "报告.html"
    doc.write_text(control,encoding='utf8')
    out = invoke("gate","--profile","prototype","--prototype",doc,"--format","json",
                 "--static-report","需求笔记第2条",code=2)
    assert any(i['code']=="PROTO-STATIC-CONFLICT" for i in out['findings'])
    assert not out['metrics']['static_report']['applied']


def test_visible_report_body_with_inert_data(tmp_path):
    doc = tmp_path / "报告.html"
    doc.write_text('<script type="application/json">{"x":1}</script><p hidden>备份</p>'
                   '<p contenteditable="false">本月到岗18人</p>',encoding='utf8')
    result = invoke("gate","--profile","prototype","--prototype",doc,"--format","json",
                    "--static-report","只交成稿的签批说明")
    assert result["metrics"]["static_report"]["applied"]
