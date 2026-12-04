"""Snapshot official pages for non-IT/private and GED date-gap audit.

This collector is intentionally read-only with respect to catalog.sqlite3. It
records what was checked on 2026-12-04, including explicit distinctions between
an individual/on-demand assessment and a calendar not located on checked pages.
It does not infer any future exam date from an annual pattern or a course date.

Run: python collect_nonit_public_gap_batch1_20261204.py
"""

from __future__ import annotations

import hashlib
import json
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path

import requests


ROOT = Path(__file__).resolve().parent
RAW = ROOT / "raw" / "nonit_public_gap_batch1_20261204"
AUDIT = ROOT / "audit_nonit_public_gap_batch1_20261204.json"
KST = timezone(timedelta(hours=9))

# The explicit URL and registration-number scope prevents dates for a similarly
# named qualification from being assigned to a different private registration.
SOURCES = {
    "ged_incheon_notices": "https://jci.ice.go.kr/ice/na/ntt/selectNttList.do?bbsId=1776&mi=10988",
    "ged_chungbuk_notices": "https://news.cbe.go.kr/cbe/na/ntt/selectNttList.do?bbsId=1800&mi=11704",
    "ged_incheon_2027_content_plan": "https://www.ice.go.kr/iss/na/ntt/selectNttInfo.do?mi=12237&nttSn=3386088",
    "ged_chungbuk_2027_content_pdf": "https://news.cbe.go.kr/upload/cbe/na/bbs_1800/2026/10/34FE0DB3-279B-D4AC-6B35-3450ED849BF3.pdf",
    "ged_incheon_guide": "https://hbm.ice.go.kr/ice/cm/cntnts/cntntsView.do?cntntsId=909&mi=11661",
    "kca_coffee_management_3": "https://www.kca-coffee.org/cms/FrCon/index.do?MENU_ID=690",
    "kca_coffee_center_courses": "https://www.kca-coffee.org/cms/FrCon/index.do?MENU_ID=660",
    "miraepass_hospital_companion": "https://www.miraepass.co.kr/info_lect/regular_pro_view.asp?lect_idx=84",
    "miraepass_integrated_living": "https://www.miraepass.co.kr/info_lect/regular_pro_view.asp?lect_idx=125",
    "nile_current_courses": "https://nile-edu.net/home/order/enroll.php?clc=00000",
    "korea_edu_current_courses": "https://www.korea-edu.net/home/order/enroll.php?clc=00000",
    "hospital_coordinator_course": "https://www.korea-edu.net/home/curriculum/info.php?item=393",
    "coffee_council_course": "https://www.korea-edu.net/home/curriculum/info.php?item=390",
    "piano_issuer_notices": "http://www.ma.or.kr/bbs/board.php?bo_table=e1",
    "nano_abacus_testinfo": "http://www.nanoedu.kr/bbs/board.php?bo_table=testinfo",
    "parkgolf_issuer_notices": "https://www.kpga7330.com/news-library/announcements",
    "hanja114_exam_calendar": "https://www.hanja114.org/common/intro/examInfoList.do",
}


def fetch_one(item: tuple[str, str]) -> tuple[str, dict]:
    key, url = item
    response = requests.get(url, headers={"User-Agent": "Mozilla/5.0"}, timeout=30)
    response.raise_for_status()
    if not response.content:
        raise ValueError(f"Empty official page: {url}")
    RAW.mkdir(parents=True, exist_ok=True)
    extension = ".pdf" if response.content.startswith(b"%PDF-") else ".html"
    path = RAW / f"{key}{extension}"
    path.write_bytes(response.content)
    return key, {
        "url": url,
        "final_url": response.url,
        "raw_path": str(path.relative_to(ROOT)).replace("\\", "/"),
        "sha256": hashlib.sha256(response.content).hexdigest(),
        "bytes": len(response.content),
        "http_status": response.status_code,
    }


def main() -> None:
    with ThreadPoolExecutor(max_workers=5) as pool:
        pages = dict(pool.map(fetch_one, SOURCES.items()))
    audit = {
        "checked_at_kst": datetime.now(KST).isoformat(timespec="seconds"),
        "purpose": "Batch 1: verify official future dates for GED and popular non-IT private qualifications",
        "catalog_writes": 0,
        "new_exam_events": 0,
        "source_pages": pages,
        "findings": [
            {
                "qualification_ids": ["PUBLIC:ged-elementary", "PUBLIC:ged-middle", "PUBLIC:ged-high"],
                "state": "2027_exam_day_not_found_on_checked_official_regional_notices",
                "year": 2027,
                "region": "인천광역시교육청, 충청북도교육청",
                "source_keys": ["ged_incheon_notices", "ged_chungbuk_notices", "ged_incheon_2027_content_plan", "ged_chungbuk_2027_content_pdf", "ged_incheon_guide"],
                "evidence": "The 2027 notice is a content plan, not an administration schedule. Incheon Education Office says exact dates require a later education-office notice. No national date is inferred from 2026.",
            },
            {
                "qualification_ids": ["PUBLIC:ged-elementary", "PUBLIC:ged-middle", "PUBLIC:ged-high"],
                "state": "2028_exam_day_not_found_on_checked_official_regional_notices",
                "year": 2028,
                "region": "인천광역시교육청, 충청북도교육청",
                "source_keys": ["ged_incheon_notices", "ged_chungbuk_notices"],
                "evidence": "No 2028 exam-day announcement was located in these checked regional notice lists as of the snapshot. This is not proof that no other region has published one.",
            },
            {
                "qualification_ids": ["P:2022-005386", "P:2024-005509"],
                "state": "issuer_self_paced_online_exam_no_common_exam_day",
                "source_keys": ["miraepass_hospital_companion", "miraepass_integrated_living"],
                "evidence": "The issuer lists continuous enrollment, a 60-day study period from enrollment, and an online exam for the exact registration numbers. A candidate's date is not a shared future event.",
            },
            {
                "qualification_ids": ["P:2020-005716", "P:2018-005392", "P:2014-6226"],
                "state": "issuer_center_course_assessment_no_common_exam_day_on_checked_pages",
                "source_keys": ["kca_coffee_management_3", "kca_coffee_center_courses"],
                "evidence": "The issuer describes course completion and an assessment in accredited education centers. The association's Barista 1/2 calendar is a different registered qualification and must not be copied.",
            },
            {
                "qualification_ids_source": "audit_nile_24_highannual_20261125.json",
                "state": "exact_registration_and_future_exam_dates_not_located_in_checked_public_catalog",
                "source_keys": ["nile_current_courses"],
                "evidence": "The current course catalog is a training enrollment page, not an issuer-wide fixed exam timetable. The 24 exact IDs in the previous audit remain unresolved.",
            },
            {
                "qualification_ids_source": "audit_hospitalcoordinator_10_highannual_20261125.json",
                "state": "provider_online_exam_without_common_calendar_on_checked_pages",
                "source_keys": ["korea_edu_current_courses", "hospital_coordinator_course"],
                "evidence": "A course provider advertises individual online tests. Provider course availability is not an issuer-wide examination date; some exact registrations are not found on this provider.",
            },
            {
                "qualification_ids_source": "audit_coffee_council_three_highannual_20261125.json",
                "state": "provider_online_exam_without_common_calendar_on_checked_pages",
                "source_keys": ["coffee_council_course", "korea_edu_current_courses"],
                "evidence": "The checked provider's online course does not provide a fixed exam date for the exact coffee-council registration.",
            },
            {
                "qualification_ids": ["P:2013-1581", "P:2018-004718"],
                "state": "future_issuer_date_not_machine_visible_on_checked_pages",
                "source_keys": ["piano_issuer_notices", "parkgolf_issuer_notices"],
                "evidence": "The music notice listing has no 2027/2028 day. The park-golf listing initially renders only a loading placeholder, so absence cannot be claimed; separate official post searches did not locate a future date. Do not extrapolate 2026 rounds.",
            },
            {
                "qualification_ids": ["P:2008-0118"],
                "state": "2027_2028_not_on_checked_issuer_exam_calendar",
                "source_keys": ["hanja114_exam_calendar"],
                "evidence": "The official calendar's listed rounds end in 2026; it shows no confirmed 2027/2028 exam day in this snapshot.",
            },
            {
                "qualification_ids": ["P:2018-001151"],
                "state": "issuer_identity_unresolved_do_not_assign_dates",
                "source_keys": ["nano_abacus_testinfo"],
                "evidence": "The linked nanoedu page is branded (주)나노암산, whereas the PQI registration names 사단법인한국나노주산암산교육협회. The page cannot safely establish a date for this registration.",
            },
        ],
    }
    AUDIT.write_text(json.dumps(audit, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"Wrote {AUDIT.name}: {len(pages)} official pages, 0 catalog writes")


if __name__ == "__main__":
    main()
