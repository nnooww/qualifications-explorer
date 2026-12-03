"""Consolidate per-qualification public schedule coverage for the 2025 annual-priority set.

Annual PQI acquisition counts only set research order. They are neither cumulative
totals nor an inclusion/exclusion rule. A missing future date is an unresolved
calendar, not proof that an exam does not exist.
"""

from __future__ import annotations

import json
import sqlite3
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta, timezone
from pathlib import Path


ROOT = Path(__file__).resolve().parent
DATABASE = ROOT / "catalog.sqlite3"
OUTPUT = ROOT / "audit_private_high_annual_recheck_20261125.json"
AS_OF = date(2026, 11, 25)


def read(name: str) -> dict:
    return json.loads((ROOT / name).read_text(encoding="utf-8"))


def recheck_index() -> dict[str, list[dict]]:
    index: dict[str, list[dict]] = defaultdict(list)
    for name in (
        "audit_private_redirect_frames_recheck_20261125.json",
        "audit_private_partner_online_modes_20261125.json",
        "audit_private_remaining_inaccessible_20261125.json",
        "audit_fpkorea_arps_cpe_recheck_20261125.json",
        "audit_nile_24_highannual_20261125.json",
        "audit_hospitalcoordinator_10_highannual_20261125.json",
        "audit_kbi_five_private_20261125.json",
        "audit_kca_coffee_three_highannual_20261125.json",
        "audit_kcha_hospital_admin_health_insurance_20261125.json",
        "audit_coffee_council_three_highannual_20261125.json",
        "audit_miraepass_two_highannual_20261125.json",
        "audit_private_remaining_28_second_probe_20261125.json",
    ):
        for item in read(name)["items"]:
            identifier = item.get("qualification_id") or item["qualification"]["id"]
            index[identifier].append({
                "audit_path": name,
                "status": item["status"],
                "finding": item.get("finding") or item.get("note") or item.get("manual_review_note"),
                "checked_source_url": item.get("checked_source_url") or item.get("checked_url") or item.get("official_source_url")
                or item.get("provider_course_url") or item.get("official_calendar_url")
                or item.get("source_url") or item.get("issuer_issued_letter_mirror")
                or item.get("official_page_url"),
            })
    singles = {
        "P:2013-2421": ("audit_kofia_investment_recheck_20261125.json", "official_live_json_no_future_date"),
        "P:2014-0915": ("audit_magicsem_amsan_recheck_20261125.json", "official_public_home_only_past_exam"),
        "P:2017-001265": ("audit_topas_online_test_20261125.json", "published_future_events_imported"),
        "P:2018-003566": ("audit_kobea_barista_2026.json", "published_future_events_imported"),
        "P:2012-0404": ("audit_brainsem_abacus_2026_27.json", "published_future_events_imported"),
        "P:2008-0204": ("audit_kkf_groomer_applications_20261125.json", "published_future_events_imported"),
        "P:2018-003772": ("audit_kaeia_erp_2026_dec.json", "published_future_events_imported"),
        "P:2017-001266": ("audit_topas_reservation_online_test_20261125.json", "published_future_events_imported"),
        "P:2019-003621": ("audit_wta_international_instructor_2026.json", "published_future_events_imported"),
        "P:2021-002870": ("audit_khca_hospital_coordinator_2026_dec.json", "published_future_events_imported"),
        "P:2008-0118": ("audit_hanja114_highannual_recheck_20261125.json", "official_calendar_last_2026_exam_expired_2027_not_published_on_page"),
        "P:2023-005987": ("audit_kdca_nft_exam_mode_20261125.json", "issuer_online_exam_application_no_public_fixed_exam_date_on_checked_page"),
    }
    for identifier, (name, status) in singles.items():
        index[identifier].append({"audit_path": name, "status": status})
    return index


def build() -> dict:
    a = read("audit_private_priority_a_20261125.json")["items"]
    b = read("audit_private_published_b_20261125.json")["items"]
    initially_missing = {item["qualification_id"]: item for item in a + b}
    if len(initially_missing) != 107:
        raise ValueError("Expected 107 unique initial no-date priority qualifications")
    rechecks = recheck_index()
    with sqlite3.connect(DATABASE) as connection:
        annual_rows = connection.execute("""
            SELECT q.id,q.name,q.managing_body,p.annual_reported_count
            FROM private_acquisition_evidence p
            JOIN qualification q ON q.id=p.qualification_id
            WHERE q.family='private' AND q.status='등록완료'
              AND p.annual_reported_count>1000
            ORDER BY p.annual_reported_count DESC,q.id
        """).fetchall()
        event_counts = dict(connection.execute("""
            SELECT qualification_id,COUNT(*) FROM exam_event
            WHERE qualification_id IS NOT NULL AND exam_start IS NOT NULL
              AND COALESCE(exam_end,exam_start)>=?
              AND (exam_end IS NULL OR exam_end>=exam_start)
              AND (result_date IS NULL OR result_date>=exam_start)
            GROUP BY qualification_id
        """, (AS_OF.isoformat(),)).fetchall())
        own_import_counts = dict(connection.execute("""
            SELECT source_id,COUNT(*) FROM exam_event
            WHERE source_id IN ('topas-online-test-20261125','kobea-barista-2026-calendar',
                                'brainsem-abacus-2026-27',
                                'topas-reservation-online-test-20261125',
                                'wta-international-instructor-3-oral-2026',
                                'wta-international-instructor-theory-2026-dec')
            GROUP BY source_id
        """).fetchall())
    if len(annual_rows) != 151:
        raise ValueError(f"Expected 151 current annual-priority qualifications, got {len(annual_rows)}")
    if not set(initially_missing).issubset({row[0] for row in annual_rows}):
        raise ValueError("An initially audited qualification left the current annual-priority set")
    items = []
    for full_rank, (identifier, name, issuer, annual) in enumerate(annual_rows, 1):
        prior = initially_missing.get(identifier)
        count = event_counts.get(identifier, 0)
        checks = rechecks.get(identifier, [])
        items.append({
            "annual_priority_rank": full_rank,
            "qualification_id": identifier,
            "registration_number": identifier.removeprefix("P:"),
            "qualification_name": name,
            "issuer": issuer,
            "annual_acquisitions_2025_for_priority_only": annual,
            "saved_future_exam_event_count": count,
            "has_saved_future_exam": count > 0,
            "initial_no_date_audit_rank": prior["rank"] if prior else None,
            "initial_source_checked": prior is not None,
            "initial_status": prior["status"] if prior else "had_saved_future_exam_at_initial_snapshot",
            "initial_checked_source_url": (prior.get("checked_source_url") or prior.get("reviewed_official_url")) if prior else None,
            "initial_audit_path": ("audit_private_priority_a_20261125.json" if prior in a else "audit_private_published_b_20261125.json") if prior else None,
            "rechecked_this_sweep": bool(checks),
            "second_pass_depth": "http_visible_text_probe_only" if checks and all(
                check["audit_path"] == "audit_private_remaining_28_second_probe_20261125.json"
                for check in checks
            ) else ("individual_or_issuer_calendar_review" if checks else "no_second_pass"),
            "recheck_audits": checks,
            "official_cumulative_acquisitions_evaluated_in_this_sweep": False,
        })
    counts = Counter(item["rechecked_this_sweep"] for item in items if item["initial_source_checked"])
    return {
        "generated_at_kst": datetime.now(timezone(timedelta(hours=9))).isoformat(timespec="seconds"),
        "as_of_date_kst": AS_OF.isoformat(),
        "scope": "Registered private qualifications with more than 1,000 PQI-reported acquisitions in 2025, used for research priority only",
        "counts": {
            "annual_priority_qualifications": len(items),
            "with_saved_future_exam": sum(item["has_saved_future_exam"] for item in items),
            "without_saved_future_exam": sum(not item["has_saved_future_exam"] for item in items),
            "initial_no_date_qualifications_with_prior_source_audit": len(initially_missing),
            "initial_no_date_qualifications_rechecked_this_sweep": counts[True],
            "initial_no_date_qualifications_not_rechecked_this_sweep": counts[False],
            "second_pass_http_visible_text_probe_only": sum(
                item["second_pass_depth"] == "http_visible_text_probe_only" for item in items
            ),
            "second_pass_individual_or_issuer_calendar_review": sum(
                item["second_pass_depth"] == "individual_or_issuer_calendar_review" for item in items
            ),
            "new_event_rows_from_this_sweep": sum(own_import_counts.values()),
            "own_import_source_counts": own_import_counts,
            "official_cumulative_acquisition_threshold_exclusions_from_this_sweep": 0,
        },
        "interpretation": "Every initial no-date qualification has a prior checked-source audit and a second pass. For 28 qualifications the second pass was an HTTP and visible-text probe only; their prior individual source audit remains the main evidence, and inaccessible or dynamic pages remain unresolved. Absence of a saved future date is not proof that no exam is scheduled. Training course dates, model résumé dates, and unverified foreign-issuer dates are excluded. Annual acquisitions are not cumulative totals; no qualification was removed on that basis.",
        "items": items,
    }


if __name__ == "__main__":
    result = build()
    OUTPUT.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(result["counts"], ensure_ascii=True, indent=2))
