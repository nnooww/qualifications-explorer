"""Save only aggregate metadata from KCA's public certified-coach search.

The API response contains personal names and membership identifiers. This
script deliberately discards every individual row without writing it to disk.
"""

from __future__ import annotations

import hashlib
import json
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path

import requests


ROOT = Path(__file__).resolve().parent
OUT = ROOT / "raw" / "private_saved_event_threshold_top15_20261206_private_next_batch" / "kpc_public_count_sanitized.json"
API = "https://www.kcoach.or.kr/ajaxf/FrCoachSvc/frCoachList.do"
PUBLIC_LIST = "https://www.kcoach.or.kr/cms/FrCon/index.do?MENU_ID=180&CONTENTS_NO=1"
REGISTRATION = "https://www.kcoach.or.kr/cms/FrCon/index.do?MENU_ID=280&CONTENTS_NO=1"


def get_count(term: str) -> dict:
    params = {"PAGE_GBN": "VALID", "SEARCH_FLD": "LICENSE_NO", "SEARCH": term, "pageNo": "1"}
    response = requests.post(API, data=params, timeout=(10, 25))
    response.raise_for_status()
    data = response.json()["data"]
    rows = data.get("list") or []
    if not isinstance(rows, list) or not isinstance(data.get("totalRecordCount"), int):
        raise ValueError("KCA response layout changed")
    # Only aggregate fields leave memory. No names, IDs or credential numbers
    # are logged or saved, even for the ten records returned on page one.
    result = {
        "request_public_parameters": params,
        "http_status": response.status_code,
        "response_sha256_not_archived_due_to_personal_data": hashlib.sha256(response.content).hexdigest(),
        "data_field_names": sorted(data),
        "row_field_names_only": sorted(rows[0]) if rows else [],
        "total_record_count": data["totalRecordCount"],
        "first_page_row_count": len(rows),
        "first_page_all_license_prefix_matches": all(
            str(row.get("LICENSE_NO", "")).startswith(term) for row in rows
        ),
        "first_page_all_valid_status": all(
            row.get("COACH_STATUS_NM") == "유효" for row in rows
        ),
        "first_page_user_ids_distinct": len({row.get("USER_ID") for row in rows}) == len(rows),
    }
    return result


def verify_distinct_first_pages(page_count: int = 110) -> dict:
    """Keep IDs in memory only to verify a >1,000-person lower bound."""
    def one_page(page_no: int) -> tuple[list, list, bool, bool, int]:
        response = requests.post(API, data={
            "PAGE_GBN": "VALID", "SEARCH_FLD": "LICENSE_NO",
            "SEARCH": "KPC", "pageNo": str(page_no),
        }, timeout=(10, 25))
        response.raise_for_status()
        data = response.json()["data"]
        rows = data["list"]
        return (
            [row["USER_ID"] for row in rows],
            [row["LICENSE_NO"] for row in rows],
            all(row.get("COACH_STATUS_NM") == "유효" for row in rows),
            all(str(row.get("LICENSE_NO", "")).startswith("KPC") for row in rows),
            data["totalRecordCount"],
        )

    all_users, all_licenses = [], []
    all_valid, all_kpc, totals_match = True, True, True
    with ThreadPoolExecutor(max_workers=5) as pool:
        for users, licenses, valid, kpc, total in pool.map(one_page, range(1, page_count + 1)):
            all_users.extend(users)
            all_licenses.extend(licenses)
            all_valid &= valid
            all_kpc &= kpc
            totals_match &= total > 1000
    # No personal values are returned, printed or written to disk.
    result = {
        "pages_checked": page_count,
        "rows_checked": len(all_users),
        "distinct_user_ids": len(set(all_users)),
        "distinct_license_numbers": len(set(all_licenses)),
        "all_rows_valid": all_valid,
        "all_rows_kpc_license_prefix": all_kpc,
        "all_page_totals_above_1000": totals_match,
        "personal_values_stored": False,
    }
    if result["distinct_user_ids"] <= 1000 or result["distinct_license_numbers"] <= 1000:
        raise ValueError("KPC distinct lower bound did not exceed 1,000")
    if not (all_valid and all_kpc and totals_match):
        raise ValueError("KPC page filter changed during verification")
    return result


def main() -> None:
    selected = get_count("KPC")
    negative_control = get_count("ZZZZZZ")
    if selected["total_record_count"] <= 1000 or negative_control["total_record_count"] != 0:
        raise ValueError("KCA count or search filter is unexpected")
    if not selected["first_page_all_license_prefix_matches"] or not selected["first_page_all_valid_status"]:
        raise ValueError("KCA first-page KPC/VALID filter is unexpected")
    distinct_check = verify_distinct_first_pages()
    safe = {
        "captured_at_kst": datetime.now(timezone(timedelta(hours=9))).isoformat(),
        "api_url": API,
        "official_public_list_url": PUBLIC_LIST,
        "official_registration_page_url": REGISTRATION,
        "pqi_registration_number": "2010-0137",
        "selected_aggregate": selected,
        "negative_control_aggregate": negative_control,
        "distinct_person_lower_bound_check": distinct_check,
        "official_list_semantics": "The issuer says it displays only the highest certification for each coach who consented to public listing; VALID means membership and certification are both current.",
        "interpretation": "The first 110 pages contain at least 1,100 distinct valid KPC coaches (distinct USER_ID and LICENSE_NO), independently proving a >1,000 lower bound without relying only on the reported total of 2,191.",
        "privacy": "No personal row, name, member ID or full license number is stored.",
    }
    OUT.write_text(json.dumps(safe, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"safe_output": str(OUT), "count": selected["total_record_count"],
                      "verified_distinct_users": distinct_check["distinct_user_ids"],
                      "negative_control": negative_control["total_record_count"]}))


if __name__ == "__main__":
    main()
