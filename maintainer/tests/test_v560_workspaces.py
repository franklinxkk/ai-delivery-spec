"""Public CLI survey, bounded prototype execution and recovery."""
import json
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
CLI = ROOT / "scripts/ai_delivery_spec_cli.py"


def run(*args):
    p = subprocess.run([sys.executable, "-B", str(CLI), *map(str, args), "--format", "json"],
                       encoding="utf8", capture_output=True, timeout=30)
    assert p.stdout, p.stderr
    obj = json.loads(p.stdout)
    assert p.returncode == obj.get("exit_code", p.returncode)
    return obj


def test_assess_the_role_not_the_suffix(tmp_path):
    task = tmp_path / "产品需求总结.md"
    task.write_text("会议记录，附件列出下一批 PRD。", encoding="utf8")
    p = run("gate", "--profile", "auto", "--artifact", task)
    assert p["status"] == "NEEDS_CLASSIFICATION" and p["exit_code"] == 5
    task.write_text("---\nartifact: problem_brief\n---\n# 需求", encoding="utf8")
    p = run("gate", "--profile", "auto", "--artifact", task)
    assert p["profile"] == "frame" and p["assessment"]["kind"] == "static_check"
    task.write_text("---\nartifact: unified_prd\nartifact_role: supporting\n---\n# 资料", encoding="utf8")
    assert run("gate", "--profile", "auto", "--artifact", task)["status"] == "NEEDS_CLASSIFICATION"
    roster = tmp_path / "人员.yaml"
    roster.write_text("title: 人员安排\nrows: [{team: 1}]", encoding="utf-8")
    assert run("triage", "--input", roster)["recommendation"] == "clarify"
    assert run("gate", "--profile", "auto", "--artifact", roster)["status"] == "NEEDS_CLASSIFICATION"
    assert run("gate", "--profile", "auto", "--artifact", ROOT / "examples/minimal-v5/intake.yaml")["profile"] == "requirement"


def test_prototype_time_budget_never_reports_pass_on_partial_read(tmp_path):
    example = ROOT / "examples/medium-review-handoff/product-prototype.html"
    first = run("gate", "--profile", "prototype", "--prototype", example, "--timeout", 0.001)
    assert first["status"] == "INCOMPLETE" and first["exit_code"] == 5 and first["prototype_inputs"] == [str(example)]
    second = run("gate", "--profile", "auto", "--artifact", example)
    assert second["status"] == "PASS" and second["profile"] == "prototype"
    report = tmp_path / "报告.html"
    report.write_text("<h1>评审</h1><!-- <button data-action='A' data-testid='B'></button> -->", encoding="utf8")
    assert run("gate", "--profile", "auto", "--artifact", report)["status"] == "NEEDS_CLASSIFICATION"


def test_no_automatic_policy_reversal_with_a_genuine_quote(tmp_path):
    sys.path.insert(0, str(ROOT / 'scripts'))
    from review_delta import main, fingerprint
    files = [tmp_path / str(n) for n in range(4)]
    a,b,c,d = files
    a.write_text("表单默认开启",encoding="utf8")
    b.write_text("表单默认关闭，退出失效。",encoding="utf8")
    def attempt(value):
        c.write_text(json.dumps(dict(sha256=fingerprint(a.read_bytes(), b.read_bytes()),
                                  edits=[dict(old="表单默认开启",new=value,quote="表单默认关闭，退出失效。")])),encoding="utf8")
        return main([str(a),str(b),"--edits",str(c),"--output",str(d)])
    assert attempt("表单永久开启")==2 and not d.exists()
    assert attempt("表单默认关闭")==2 and not d.exists()
    assert attempt("表单默认关闭，退出失效")==0 and d.read_bytes()=="表单默认关闭，退出失效".encode()
