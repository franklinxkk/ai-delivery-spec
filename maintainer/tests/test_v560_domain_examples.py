"""Check the business examples, including partial reviews that aren't past due."""
import sys
import subprocess
from pathlib import Path
import yaml
import pytest

ROOT = Path(__file__).resolve().parents[2]


def query(*args):
    run = subprocess.run([sys.executable, "-B", "scripts/query_domain.py", *args],
                         cwd=ROOT, capture_output=True, check=True, text=True, encoding="utf-8")
    return yaml.safe_load(run.stdout)


@pytest.mark.parametrize("domain,alias,context", [
    ("traffic", "临时换车", "托运人"),
    ("crm", "同一客户两次询价", "采购"),
    ("education-it", "毕业资格", "学分"),
    ("oa", "会签付款", "财务"),
    ("medical-hospital-it", "标本类型", "葡萄糖"),
    ("data-product", "受控计算", "明细外发"),
    ("ai-native", "转错组", "值班组"),
    ("media-knowledge", "镜头动作", "画面做了"),
])
def test_business_example(domain, alias, context):
    hits = query("--domain", domain, "--search", alias, "--limit", "5")["hits"]
    assert any(context in h["excerpt"] and h["status"] == "candidate" for h in hits)


def test_review_scope_is_independent_of_deadline():
    rows = query("--domain", "ai-native", "--source-detail", "full", "--section", "权限隐私")
    sources = yaml.safe_load((ROOT / "references/domains/domain-sources.yaml").read_text(encoding="utf-8"))
    pending = {s["id"] for s in sources["sources"] if s.get("requires_recheck")}
    for row in rows["source_refs"]:
        if row["id"] in pending:
            assert row["binding_use"] == "reverify_source_before_use"
            assert row["id"] in rows["source_refresh_warning"]
    result = query("--domain", "ai-native", "--search", "标注过渡期")
    for hit in result["hits"]:
        for ref in pending.intersection(hit["source_refs"]):
            assert ref in result["source_refresh_warning"]


def test_case_title_does_not_relabel_the_workflow_table():
    public_doc = query("--domain", "oa", "--search", "公文流转")["hits"]
    assert any(h["section"] == "Core Workflows" and "issued" in h["excerpt"] for h in public_doc)
    example = query("--domain", "oa", "--section", "会签通过后，报销款去了哪里")
    assert "800" in example["selected_sections"][0]
