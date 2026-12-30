#!/usr/bin/env python3
"""Validate domain sources."""

from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path
from urllib.parse import urlparse

import yaml


ROOT = Path(__file__).resolve().parents[3]
REGISTRY = ROOT / "references" / "domains" / "domain-sources.yaml"
TRUSTED_HOST_SUFFIXES = (
    "iso.org",
    "nist.gov",
    "cac.gov.cn",
    "nhc.gov.cn",
    "moe.gov.cn",
    "mot.gov.cn",
    "npc.gov.cn",
    "samr.gov.cn",
    "miit.gov.cn",
    "saac.gov.cn",
    "hl7.org",
    "dicomstandard.org",
    "dicom.nema.org",
    "w3.org",
    "openlineage.io",
    "json-schema.org",
    "omg.org",
    "openapis.org",
    "asyncapi.com",
    "cloudevents.io",
    "nda.gov.cn",
    "mof.gov.cn",
    "sc.gov.cn",
    "europa.eu",
    "oecd.org",
    "unesco.org",
    "modelcontextprotocol.io",
    "c2pa.org",
    "iptc.org",
    "iiif.io",
    "pbcore.org",
    "loc.gov",
    "digitizationguidelines.gov",
    "mpeg.org",
    "nrta.gov.cn",
    "jyj.panjin.gov.cn", "www.sic.gov.cn", "paper.jyb.cn",
    "www.beijing.gov.cn", "app.www.gov.cn", "policy.mofcom.gov.cn",
    "wsjk.ln.gov.cn", "wjw.fj.gov.cn", "www.szns.gov.cn",
    "www.nhsa.gov.cn", "wjw.fujian.gov.cn", "www.sastind.gov.cn",
)
VENDOR_HOST_SUFFIXES = (
    "weaver.com.cn",
    "seeyon.com",
    "landray.com.cn",
    "open.feishu.cn",
    "open.dingtalk.com",
    "microsoft.com",
    "salesforce.com",
    "hubspot.com",
    "tencent.com.cn", "qwenwork.cn", "feishu.cn",
    "nvidia.com",
    "twelvelabs.io",
    "www.anthropic.com",
)
OFFICIAL_GITHUB_PREFIXES = (
    "/open-dingtalk",
    "/larksuite",
    "/openai/codex",
    "/qwenlm/qwen-code",
)
VENDOR_AUTHORITY_TYPES = {
    "vendor_whitepaper",
    "vendor_product_docs",
    "vendor_case_library",
    "vendor_open_source",
}


def freshness_issue(source: dict, today: date) -> str | None:
    key = f"{source.get('id')} [{', '.join(map(str, source.get('domains') or []))}]"
    verified, interval = source.get("last_verified_at"), source.get("refresh_days")
    try:
        if isinstance(verified, str):
            verified = date.fromisoformat(verified)
        if type(verified) is not date or type(interval) is not int or interval <= 0:
            raise ValueError
        due = verified + timedelta(days=interval)
    except (ValueError, OverflowError):
        return f"{key} needs last_verified_at (ISO date) and refresh_days (positive integer)"
    if verified > today:
        return f"{key} last_verified_at {verified} is after {today}"
    if today > due:
        return (f"{key} source verification is stale by {(today - due).days} days "
                f"(age {(today - verified).days} days, due {due}). Recheck the cited source and its applicability.")
    return None


def main() -> int:
    registry = yaml.safe_load(REGISTRY.read_text(encoding="utf-8"))
    effect_classes = registry.get("policy", {}).get("effect_classes", {})
    failures: list[str] = []
    seen_ids: set[str] = set()
    seen_urls: set[str] = set()
    today = date.today()
    for source in registry.get("sources", []):
        source_id = source.get("id")
        if not source_id or source_id in seen_ids:
            failures.append(f"missing or duplicate source ID: {source_id}")
        seen_ids.add(source_id)
        for field in (
            "domains",
            "title",
            "issuer",
            "authority_type",
            "url",
            "status",
            "jurisdiction",
            "applicability",
            "product_mapping",
            "last_verified_at",
            "refresh_days",
        ):
            if source.get(field) in (None, "", []):
                failures.append(f"{source_id} missing {field}")
        if source.get("effect_class") not in effect_classes:
            failures.append(f"{source_id} missing or invalid effect_class")

        url = source.get("url", "")
        parsed = urlparse(url)
        if parsed.scheme != "https" or not parsed.netloc:
            failures.append(f"{source_id} must use a valid HTTPS URL: {url}")
        host = parsed.netloc.lower().split(":")[0]
        authority_type = source.get("authority_type")
        government_or_standard = any(
            host == suffix or host.endswith("." + suffix) for suffix in TRUSTED_HOST_SUFFIXES
        )
        vendor_host = any(
            host == suffix or host.endswith("." + suffix) for suffix in VENDOR_HOST_SUFFIXES
        )
        official_github = host == "github.com" and any(
            parsed.path.lower().startswith(prefix) for prefix in OFFICIAL_GITHUB_PREFIXES
        )
        if authority_type in VENDOR_AUTHORITY_TYPES:
            if not (vendor_host or official_github):
                failures.append(f"{source_id} uses an unregistered vendor authority: {host}{parsed.path}")
            for field in ("evidence_role", "claim_limit"):
                if not source.get(field):
                    failures.append(f"{source_id} vendor evidence missing {field}")
        elif authority_type == "official_project_release":
            parts = parsed.path.strip("/").split("/")
            if host != "github.com" or len(parts) != 5 or parts[:4] != [
                "modelcontextprotocol", "servers", "releases", "tag"
            ] or not parts[4]:
                failures.append(f"{source_id} uses an unregistered project release: {url}")
            if source.get("effect_class") != "design_guidance" or not (
                source.get("claim_limit") and source.get("verification_evidence", {}).get("method_and_limit")
            ):
                failures.append(f"{source_id} project release needs bounded guidance and verification evidence")
        elif not government_or_standard:
            failures.append(f"{source_id} uses an unregistered authority host: {host}")
        if url in seen_urls:
            failures.append(f"duplicate source URL: {url}")
        seen_urls.add(url)

        if issue := freshness_issue(source, today):
            failures.append(issue)
        if "draft" in str(source.get("status", "")).lower() and "hard stop" in str(source.get("product_mapping", "")).lower():
            failures.append(f"{source_id} maps a draft source to a hard-stop rule")

    if len(seen_ids) < 20:
        failures.append("source registry is too small for the declared built-in domains")

    if failures:
        for item in failures:
            print(f"FAIL: {item}")
        return 1
    print(f"PASS: {len(seen_ids)} sources")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
