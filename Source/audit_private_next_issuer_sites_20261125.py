"""Record which issuer sites were accessible during the five-issuer sweep."""

from __future__ import annotations

import hashlib
import json
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path

import requests


ROOT = Path(__file__).resolve().parent
AUDIT = ROOT / "audit_private_next_pqi_20261125.json"
OUTPUT = ROOT / "audit_private_next_issuer_sites_20261125.json"
PROBES = {
    "창의와인성 사회적협동조합": "https://www.bigidea.or.kr/",
    "사단법인국제민간자격전문협회": "https://iaqa.hompee.net/",
    "(사)한국능력교육개발원": "https://www.caeaedu.or.kr/caea/bbs/board.php?bo_table=notice",
}


def main() -> None:
    items = json.loads(AUDIT.read_text(encoding="utf-8"))["items"]
    sites = defaultdict(Counter)
    for item in items:
        sites[item["issuer"]][item.get("issuer_website") or "(PQI 홈페이지 미등록)"] += 1
    checks = {}
    for issuer, url in PROBES.items():
        record = {"url": url}
        try:
            response = requests.get(url, timeout=15)
            content = response.content
            record.update({
                "http_status": response.status_code,
                "final_url": response.url,
                "bytes": len(content),
                "sha256": hashlib.sha256(content).hexdigest(),
            })
            if issuer == "사단법인국제민간자격전문협회":
                path = ROOT / "raw/private_next_iaqa_404_20261125.html"
                path.write_bytes(content)
                record["raw_path"] = str(path.relative_to(ROOT)).replace("\\", "/")
                record["classification"] = (
                    "hompee_404_error_page" if "errorCd=404" in response.url else "site_response_review_needed"
                )
            elif issuer == "(사)한국능력교육개발원":
                record["raw_path"] = "raw/private_next_caea_notice_20261125.html"
                record["classification"] = "official_notice_list; no qualification exam notice in its two public posts"
        except requests.RequestException as error:
            record.update({"classification": "connection_failed", "error_type": type(error).__name__,
                           "error_summary": str(error).splitlines()[0][:350]})
        checks[issuer] = record
    result = {
        "checked_at_kst": datetime.now(timezone(timedelta(hours=9))).isoformat(timespec="seconds"),
        "issuer_pqi_website_counts": {issuer: dict(counts) for issuer, counts in sorted(sites.items())},
        "site_probes": checks,
        "limit": "Access failure and a blank PQI schedule field do not prove no exam. Official calendar is separately saved for P:2008-0125.",
    }
    OUTPUT.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"issuers": len(sites), "probes": {key: value["classification"]
                                                    for key, value in checks.items()}}, ensure_ascii=False))


if __name__ == "__main__":
    main()
