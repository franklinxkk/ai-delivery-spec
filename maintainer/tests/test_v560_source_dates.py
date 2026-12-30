"""Check refresh boundaries independently of the system date."""
from datetime import date
from pathlib import Path
import runpy

freshness_issue = runpy.run_path(str(Path(__file__).resolve().parents[1] / "tools/validators/validate_domain_sources.py"))["freshness_issue"]


def test_source_deadline():
    source = dict(id="S1", domains=["oa"], last_verified_at="2026-11-13", refresh_days=30)
    assert freshness_issue(source, date(2026, 12, 13)) is None
    issue = freshness_issue(source, date(2026, 12, 18))
    assert "S1 [oa]" in issue and "stale by 5 days" in issue and "age 35 days, due 2026-12-13" in issue
    for bad in [None, False, -5, 0, 9999999999, "tomorrow"]:
        assert freshness_issue(dict(source, refresh_days=bad), date(2026, 11, 14))
    for bad in [None, False, "2026-02-29", "2026-12-19"]:
        assert freshness_issue(dict(source, last_verified_at=bad), date(2026, 12, 18))
