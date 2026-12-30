"""End-to-end scanner outputs and bounded editing suggestions."""
import json
from pathlib import Path
import subprocess
import sys

import pytest

SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"
sys.path.insert(0, str(SCRIPTS))
from scan_requirement_ambiguity import inspect_content, scan, scan_closure, scan_reuse
from scan_prototype_css import scan as scan_css


def run(script, path, *args, expected=0):
    result = subprocess.run([sys.executable, "-B", "-X", "utf8", str(SCRIPTS / script), str(path), *args],
                            capture_output=True, encoding="utf-8")
    assert result.returncode == expected, result.stdout + result.stderr
    assert not result.stderr
    return result.stdout


@pytest.mark.parametrize("text,ask", [
    ("按指标库 M-01 原值展示完成率，页面不计算。", False),
    ("完成率沿用指标METRIC-A。", False),
    ("完成率等于本月完成数除以本月受理数，每个申请仅算一次。", False),
    ("完成率分母为本月受理数，按单号去重。", False),
    ("完成率：90%。", True),
    ("完成率暂用产品经理指定的分母，后续口径待定。", True),
    ("完成率不引用指标 M-01。", True),
    ("完成率引用既有指标 METRIC-A，但要重算。", True),
    ("完成率；分母待定。", True),
    ("完成率：90%，订单金额引用指标 M-01。", True),
    ("建议完成率等于本月完成数除以本月受理数。", True),
    ("完成率引用指标 M-01。通过率为90%。", True),
    ("完成率引用指标库。", True),
])
def test_metric_definition_and_reference_need_local_evidence(text, ask):
    result = inspect_content(text)
    assert any(i["kind"] == "metric-population" for i in result["findings"]) == ask


@pytest.mark.parametrize("source", [
    "申请状态由流程引擎维护。", "订单状态以支付系统回执为准。", "由调度员更新车辆状态。",
])
def test_authority_for_another_action_does_not_answer_this_one(source):
    assert not any(f["kind"] == "state-authority" for f in scan_closure(source))
    text = source + "\n当前状态为待审核。\n审核结束后，系统将更新记录状态。"
    finding, = [f for f in scan_closure(text) if f["kind"] == "state-authority"]
    assert finding["line"] == 3 and "审核结束后" in finding["text"]
    assert finding["advisory"] and "由谁" in finding["action"]


def test_state_question_visible_in_markdown(tmp_path):
    path = tmp_path / "申请.md"
    path.write_text("# 审核\n当前状态为待审核。审核结束后，系统将更新记录状态。", encoding="utf-8")
    report = run("scan_requirement_ambiguity.py", path, "--profile", "closure")
    assert "line 2 " in report and "审核结束后" in report and "由谁" in report
    assert any(f["kind"] == "state-authority" for f in scan_closure("申请状态由谁维护？"))


@pytest.mark.parametrize("size,code", [(14, 0), (9, 1), (None, 2)])
def test_css_single_json_object_and_text_status(tmp_path, size, code):
    path = tmp_path / "图表 样式.html"
    if size:
        path.write_text(f"<style>button{{font-size:{size}px}}</style><button>保存</button>", encoding="utf-8")
    result = json.loads(run("scan_prototype_css.py", path, "--format", "json", expected=code))
    assert [f["kind"] for f in result["findings"]] == (["unreadable-type-scale"] if code == 1 else [])
    if code == 2:
        assert result["status"] == "BLOCKED" and path.name in result["error"]
    assert run("scan_prototype_css.py", path, expected=code).startswith("FAIL:" if code else "PASS:")


def test_type_scale_declarations_use_property_boundaries_and_literal_px():
    html = """<style>
      .label { --font-size: 7px; font-size:15px; content:"a; font-size:3px;" }
      .label { /*font-size:5px*/ color: blue }
      #repeat {font-size:10px} #repeat {font-size:11px}
      #rule { color:gray; FONT-SIZE:10.5px }
    </style>
    <p id="inline" style="font-size:10.25px">A</p>
    <svg><text id="svg" font-size="9px">B</text>
    <text id="override" font-size="9px" style="font-size:13px">C</text></svg>"""
    assert [f["selector"] for f in scan_css(html)] == ["#rule", "#inline", "#svg"]


def test_type_scale_does_not_guess_pixels_or_collapse_conditional_rules():
    html = """<style>
      .a{font-size:60%}.b{font-size:.6em}.c{font-size:.6rem}
      .d{font-size:clamp(7px, 1vw, 16px)}.e{font-size:var(--size)}
    </style><svg><text font-size="8">A</text></svg>"""
    assert not scan_css(html)
    css = ".x{font-size:9px}@media print{.x{font-size:14px}}.y{font-size:8px!important;font-size:12px}"
    assert [f["selector"] for f in scan_css(css) if f["kind"] == "unreadable-type-scale"] == [".x", ".y"]


@pytest.mark.parametrize("language", ["zh-CN", "en-US"])
def test_type_scale_gate_gives_font_advice_not_selector_advice(tmp_path, language):
    page = tmp_path / "monthly.html"
    page.write_text('<main data-testid="page-VIEW-MONTH"><i id="unit" style="font-size:10.5px">kg</i></main>', "utf-8")
    result = json.loads(run("ai_delivery_spec_cli.py", "gate", "--prototype", str(page),
                            "--profile", "prototype", "--language", language, "--format", "json", expected=2))
    item = next(f for f in result["findings"] if f["code"] == "PROTO-CSS-UNREADABLE-TYPE-SCALE")
    assert item["ref"] == "#unit" and item["severity"] == "BLOCK"
    assert "10.5px" in item["message"] and "11px" in item["cause"]
    assert ("计算字号" if language == "zh-CN" else "computed font size") in item["how_to_fix"]
    assert "!important" not in item["cause"] + item["how_to_fix"]


def test_layout_default_is_local_and_does_not_authorize_a_policy():
    for sentence in ("默认纵向，改成横向只改变方向", "| 柱体方向 | 默认横向 |", "默认水平。", "默认右对齐"):
        assert not scan(sentence)
    for sentence in ("默认纵向或横向。", "默认纵向（待确认）。", "默认处理。", "自动纵向。", "默认取最新。",
                     "默认纵向，默认待定。", "默认横向；超时自动通过审批。"):
        assert [f["kind"] for f in scan(sentence)] == ["undefined-default"], sentence
    policy = "默认横向，补考成绩默认取最新。"
    assert [f["kind"] for f in scan(policy)] == ["undefined-default"]
    assert "policy-basis" in {f["kind"] for f in inspect_content(policy)["findings"]}


GUIDANCE = "只读接口返回的记录数组在 items 中。先在「结果路径」填 items，再选择分类或日期和数值列。"


def sections(body):
    return "".join(f"## {name}\n{body}\n" for name in ("共用配置", "分类", "趋势"))


def test_reuse_only_on_request_and_only_fails_by_explicit_flag(tmp_path):
    path = tmp_path / "报表 样章.md"
    path.write_text(f"# 报表\n{GUIDANCE}\n## 柱形图\n数值选数量。\n{GUIDANCE}\n## 折线图\n{GUIDANCE}", "utf-8")
    script = "scan_requirement_ambiguity.py"
    args = (script, path, "--format", "json")
    assert not any(f["kind"] == "repeated-guidance" for f in json.loads(run(*args))["findings"])
    reuse = (*args, "--profile", "reuse")
    report = run(*reuse)
    finding, = json.loads(report)["findings"]
    assert finding["kind"] == "repeated-guidance" and finding["advisory"]
    assert finding["lines"] == [2, 5, 7] and finding["text"] == GUIDANCE
    assert finding["action"] in run(script, path, "--profile", "reuse")
    assert report == run(*reuse, "--fail-on-findings", expected=1)


def test_reuse_distinguishes_data_from_headers_references_and_examples():
    row = f"| 记录位置 | {GUIDANCE} |"
    table = f"| 配置项 | {GUIDANCE} |\n|:---|---:|\n{row}"
    result, = scan_reuse(sections(table))
    assert result["text"] == row and result["lines"] == [4, 8, 12]
    for body in ("选择列。", f"> {GUIDANCE}", f"详见表 1。{GUIDANCE}", f"<!-- {GUIDANCE} -->",
                 f"~~~md\n{GUIDANCE}\n~~~", f"    {GUIDANCE}", f"### 示例\n{GUIDANCE}"):
        assert not scan_reuse(sections(body)), body
    assert not scan_reuse(sections(GUIDANCE).replace("items", "rows", 1))
    assert not scan_reuse("# 共用配置\n" + (GUIDANCE + "\n") * 4)
