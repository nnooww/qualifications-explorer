"""Audit official future-date gaps for four popular private-qualification issuers.

The raw pages were captured on 2026-12-04. This file validates their identity
and writes an audit only; it never inserts a guessed date into catalog.sqlite3.
"""

from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

from bs4 import BeautifulSoup


ROOT = Path(__file__).resolve().parent
RAW = ROOT / "raw" / "nonit_private_gap_batch2_20261204"
AUDIT = ROOT / "audit_nonit_private_gap_batch2_20261204.json"
KST = timezone(timedelta(hours=9))
SOURCES = {
    "kcha_notices": "http://www.kcha.or.kr/center/board/notice/list",
    "cica_pqi": "https://www.pqi.or.kr/inf/qul/infQulBasDetail.do?searchQulId=584",
    "kapo_qualification": "https://www.kapo100.org/page/?M2_IDX=19371&SCL_CODE=8dxb955b",
    "kapo_home": "https://www.kapo100.org/",
    "pet_501": "https://www.korea-edu.net/home/curriculum/info.php?item=501",
    "pet_502": "https://www.korea-edu.net/home/curriculum/info.php?item=502",
    "pet_557": "https://www.korea-edu.net/home/curriculum/info.php?item=557",
}


def page_info(key: str, url: str) -> tuple[dict, BeautifulSoup, str]:
    path = RAW / f"{key}.html"
    raw = path.read_bytes()
    soup = BeautifulSoup(raw, "html.parser")
    visible = BeautifulSoup(raw, "html.parser")
    for tag in visible(["script", "style", "noscript"]):
        tag.decompose()
    text = visible.get_text(" ", strip=True)
    return ({
        "url": url,
        "raw_path": str(path.relative_to(ROOT)).replace("\\", "/"),
        "sha256": hashlib.sha256(raw).hexdigest(),
        "bytes": len(raw),
        "http_status_at_capture": 200,
    }, soup, text)


def main() -> None:
    pages = {}
    content = {}
    for key, url in SOURCES.items():
        pages[key], soup, text = page_info(key, url)
        content[key] = (soup, text)

    _, kcha = content["kcha_notices"]
    _, pqi = content["cica_pqi"]
    _, kapo = content["kapo_qualification"]
    kapo_home_soup, _ = content["kapo_home"]
    if not all(term in kcha for term in ("병원행정사", "건강보험사")):
        raise ValueError("KCHA notice listing no longer identifies both qualifications")
    if "2027" in kcha or "2028" in kcha:
        raise ValueError("KCHA listing now mentions a future year; inspect the notice")
    if "2008-0429" not in pqi or "2026년도 국가공인 신용관리사 자격시험 시행 공고" not in pqi:
        raise ValueError("PQI credit manager notice/registration identity changed")
    if "2027" in pqi or "2028" in pqi:
        raise ValueError("PQI detail now mentions a future year; inspect the notice")
    if "2012-1381" not in kapo or "검정필기시험" not in kapo:
        raise ValueError("KAPO qualification description changed")
    if not any("exam.dumin.co.kr/login/" in link.get("href", "")
               for link in kapo_home_soup.select("a[href]")):
        raise ValueError("KAPO exam portal link missing")
    for key, registration in (("pet_501", "2017-001391"),
                              ("pet_502", "2017-002050"),
                              ("pet_557", "2017-004414")):
        normalized = re.sub(r"\s+", "", content[key][1])
        if registration not in normalized or "온라인시험" not in normalized:
            raise ValueError(f"Pet course provider identity/method changed: {key}")

    audit = {
        "checked_at_kst": datetime.now(KST).isoformat(timespec="seconds"),
        "purpose": "Batch 2: check new official dates for high-volume non-IT private qualifications",
        "catalog_writes": 0,
        "new_exam_events": 0,
        "source_pages": pages,
        "findings": [
            {
                "qualification_ids": ["P:2008-0033", "P:2008-0389"],
                "state": "2027_2028_exam_date_not_found_on_checked_issuer_notice_listing",
                "source_keys": ["kcha_notices"],
                "evidence": "The KCHA notice listing identifies both qualifications and shows 2026 notices and results. Its captured visible notice list has no 2027 or 2028 entry. Earlier exact 2026-11-08 issuer letter is preserved in audit_kcha_hospital_admin_health_insurance_20261125.json; do not repeat its expired date.",
                "limit": "The checked listing may not cover every issuer channel; absence from the listing is not proof no future exam will be announced.",
            },
            {
                "qualification_ids": ["P:2008-0429"],
                "state": "2027_2028_exam_date_not_published_on_checked_pqi_detail",
                "source_keys": ["cica_pqi"],
                "evidence": "The current PQI detail lists registration 2008-0429 and a 2026 국가공인 신용관리사 exam PDF only. A third-party 2027-08-29 date is labelled 예상 and is not authoritative.",
                "limit": "The issuer cica.or.kr did not respond on direct checks; this finding is limited to the current PQI detail and prior audit.",
            },
            {
                "qualification_ids": ["P:2012-1381"],
                "state": "issuer_course_assessment_no_public_common_future_day_on_checked_pages",
                "source_keys": ["kapo_qualification", "kapo_home"],
                "evidence": "The issuer's exact-registration page describes course work and a written assessment. The public home links to a login-only exam portal. A course opening date is not a shared examination date.",
            },
            {
                "qualification_ids": ["P:2017-001391", "P:2017-002050", "P:2017-004414"],
                "state": "checked_education_provider_individual_online_exam_no_common_future_day",
                "source_keys": ["pet_501", "pet_502", "pet_557"],
                "evidence": "The education operator's pages name each exact registration and describe online study followed by an individual online exam; none supplies a shared future exam day.",
                "limit": "This provider's process does not establish the schedules, if any, of every other issuer channel.",
            },
        ],
        "capture_note": "KCHA /center/calendar/list returned HTTP 404 during this batch and is not used as negative evidence.",
    }
    AUDIT.write_text(json.dumps(audit, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"audit": AUDIT.name, "sources": len(pages), "new_events": 0}, ensure_ascii=False))


if __name__ == "__main__":
    main()
