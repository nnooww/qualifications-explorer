"""Write an honest coverage snapshot for the non-Q-Net national source sweep."""

from __future__ import annotations

import hashlib
import json
import sqlite3
import sys
from collections import Counter
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo


ROOT = Path(__file__).resolve().parent
DB = ROOT / "catalog.sqlite3"
OUT = ROOT / "audit_national_non_qnet_coverage_20261125.json"
SOURCES = (
    "kcg-lifeguard-live-20261125",
    "kams-2027-physician-specialist",
    "fowi-forest-healing-2027",
    "winz-wood-education-2026-13",
    "seaman-2026-dec-cbt",
    "ts-rail-2026-amended-windows",
)

CHECKED = (
    {
        "status": "detailed_exam_portal_inaccessible",
        "names": [
            "경량항공기조종사", "교통안전관리자", "버스운전자격", "부조종사",
            "사업용조종사", "운송용조종사", "운항관리사", "자가용조종사",
            "전문항공교통관제사", "초경량비행장치조종자", "택시운전자격",
            "항공교통관제사", "항공기관사", "항공사", "항공정비사",
            "화물운송종사자격",
        ],
        "official_url": "https://main.kotsa.or.kr/portal/contents.do?menuCode=01050500",
        "schedule_portal": "https://lic.kotsa.or.kr/",
        "finding": "The official overview sends applicants to the TS licensing portal, which returned a security-page redirect loop to automated requests. This is an access limit, not evidence that no exam is scheduled. The rail window HWP was obtained separately.",
    },
    {
        "status": "checked_2026_calendar_no_later_exact_day",
        "names": ["도선사", "산지경매사", "선박안전관리사", "선박조리사",
                  "수면비행선박조종사", "운항사", "의료관리자", "전자기관사", "통신사"],
        "official_url": "https://lems.seaman.or.kr/Lems/LAExamSchedule/selectLAExamScheduleView.do",
        "finding": "The published annual table is for 2026. Its December CBT round popups list only the three imported catalog names. Several other titles are annual, on-demand, or individual registration paths; no 2027 exact date is shown on this checked table.",
    },
    {
        "status": "checked_2026_calendar_no_later_exact_day",
        "names": ["건강운동관리사", "스포츠지도사"],
        "official_url": "https://sqms.kspo.or.kr/info/schedPlan.kspo",
        "finding": "The checked annual qualification grade pages display 2026 plans, with no new 2027 exam date. Other grade-specific pages require separate confirmation.",
    },
    {
        "status": "checked_2026_calendar_no_later_exact_day",
        "names": ["건축사", "건축물에너지평가사"],
        "official_urls": [
            "https://www.kira.or.kr/jsp/main/01/01.jsp?ba_id=263386&mode=read",
            "https://min24.energy.or.kr/nbea/front/conts/103003000.do",
        ],
        "finding": "The checked issuer pages show 2026 notices/calendars. A 2027 date was not found in those checked notices; this is not an exhaustive future-notice audit.",
    },
    {
        "status": "checked_2026_calendar_no_later_exact_day",
        "names": ["유통관리사", "맞춤형화장품조제관리사"],
        "official_urls": [
            "https://license.korcham.net/co/examguide03.do?cd=0201&mm=31",
            "https://license.korcham.net/co/examguide03.do?cd=0202&mm=34",
        ],
        "finding": "The official detailed pages list 2026 rounds ending in November and September respectively; no 2027 round appears on these checked pages.",
    },
    {
        "status": "checked_2026_calendar_no_later_exact_day",
        "names": ["스마트농업관리사", "치유농업사"],
        "official_urls": [
            "https://www.koat.or.kr/board/notice/16270/view.do",
            "https://www.rda.go.kr/board/board.do?dataNo=100000813224&mode=view&prgId=nei_ancmttEntry",
        ],
        "finding": "The checked 2026 plans have concluded their exam stages. Later result announcements are not exam days, and no 2027 exact date was found in these checked notices.",
    },
    {
        "status": "month_only_preliminary_notice",
        "names": ["나무의사"],
        "official_url": "https://namudr.kifds.or.kr/customer/notice/noticeDetail.do?boardId=240&noticeCheck=1&MENU_ID=G-01-00",
        "finding": "The 2027 1st stage is stated only as February and the 2nd stage only as July. Exact dates were not announced in the checked preliminary notice; detailed plan is due 2026-12-01.",
    },
    {
        "status": "open_ended_practical_period_no_verified_future_day",
        "names": ["반려동물행동지도사"],
        "official_url": "https://apms.epis.or.kr/pet/home/kor/M114193664/contents.do",
        "finding": "The official 2026 page says practical exams start 2026-10-10 but gives no end day or individual dates. A verified post-2026-11-25 day cannot be extracted from that table. MAFRA's 2026-05-29 release reports 634 cumulative passers, relevant to the user's 1,000-acquisition filter.",
        "acquisition_source_url": "https://mafra.go.kr/home/5109/subview.do?enc=Zm5jdDF8QEB8JTJGYmJzJTJGaG9tZSUyRjc5MiUyRjU3ODA0MyUyRmFydGNsVmlldy5kbyUzRg%3D%3D",
    },
)


def main() -> None:
    sys.path.insert(0, str(ROOT / "web"))
    from search_index import visible_qualification_sql
    from server import qualifications

    with sqlite3.connect(DB) as connection:
        connection.row_factory = sqlite3.Row
        no_future_sql = """
            SELECT q.id, q.name FROM qualification q
            WHERE q.family='national_professional'
            AND NOT EXISTS (SELECT 1 FROM qnet_catalog_map m WHERE m.qualification_id=q.id)
            AND NOT EXISTS (SELECT 1 FROM exam_event e WHERE e.qualification_id=q.id
                            AND e.exam_end >= '2026-11-25')
        """
        remaining = {row["name"]: row["id"] for row in connection.execute(no_future_sql)}
        visible_sql = no_future_sql + f" AND {visible_qualification_sql(connection)}"
        visible_remaining = {row["name"] for row in connection.execute(visible_sql)}
        checked_names = set()
        for group in CHECKED:
            for name in group["names"]:
                if name in checked_names or name not in remaining:
                    raise ValueError(f"Checked name duplicated or no longer missing: {name}")
                checked_names.add(name)
        reason_counts = Counter(group["status"] for group in CHECKED for _ in group["names"])
        source_rows = []
        for source in SOURCES:
            row = connection.execute(
                "SELECT id,title,provider,source_url,raw_path,sha256 FROM source_dataset WHERE id=?", (source,)
            ).fetchone()
            if not row:
                raise ValueError(f"Missing imported source: {source}")
            row = dict(row)
            raw = ROOT / row["raw_path"]
            row["raw_exists"] = raw.is_file()
            row["raw_sha256_matches"] = raw.is_file() and hashlib.sha256(raw.read_bytes()).hexdigest() == row["sha256"]
            row["event_count"] = connection.execute(
                "SELECT count(*) FROM exam_event WHERE source_id=?", (source,)
            ).fetchone()[0]
            if not row["raw_sha256_matches"] or row["event_count"] == 0:
                raise ValueError(f"Source raw or rows invalid: {source}")
            source_rows.append(row)
        placeholders = ",".join("?" for _ in SOURCES)
        imported_count = connection.execute(
            f"SELECT count(DISTINCT qualification_id) FROM exam_event WHERE source_id IN ({placeholders})",
            SOURCES,
        ).fetchone()[0]
        duplicate_source_keys = connection.execute(
            f"SELECT source_id,source_record_id,count(*) n FROM exam_event "
            f"WHERE source_id IN ({placeholders}) GROUP BY source_id,source_record_id HAVING n>1",
            SOURCES,
        ).fetchall()
        invalid_dates = connection.execute(
            f"SELECT id FROM exam_event WHERE source_id IN ({placeholders}) "
            "AND (exam_start IS NULL OR exam_end < exam_start "
            "OR (registration_start IS NOT NULL AND registration_end < registration_start))",
            SOURCES,
        ).fetchall()
        fk_issues = connection.execute("PRAGMA foreign_key_check").fetchall()
        if duplicate_source_keys or invalid_dates or fk_issues:
            raise ValueError("Duplicate source keys, invalid dates, or foreign key issues")
        checks = []
        for query, expected_id, expected_date in (
            ("수상구조사", "NP:수상구조사", "2026-11-28"),
            ("1급 항해사", "NP:항해사", "2026-12-02"),
            ("3급 항해사", "NP:항해사", "2026-12-03"),
            ("5급 기관사", "NP:기관사", "2026-12-03"),
            ("소형선박조종사", "NP:소형선박조종사", "2026-12-04"),
            ("철도교통관제사", "NP:철도교통관제사", "2026-11-25"),
            ("철도차량운전면허", "NP:철도차량운전면허", "2026-11-25"),
            ("목재교육전문가", "NP:목재교육전문가", "2026-12-05"),
        ):
            data = qualifications(connection, {"q": [query], "limit": ["5"]})
            first = data["items"][0] if data["items"] else None
            if not first or (first["id"], first["next_exam_start"]) != (expected_id, expected_date):
                raise ValueError(f"Representative search changed: {query}: {first}")
            checks.append({"query": query, "id": first["id"],
                           "next_exam_start": first["next_exam_start"],
                           "next_exam_end": first["next_exam_end"],
                           "next_exam_title": first["next_exam_title"]})
    unknown = sorted(set(remaining) - checked_names)
    report = {
        "checked_at_kst": datetime.now(ZoneInfo("Asia/Seoul")).isoformat(timespec="seconds"),
        "scope": "Non-Q-Net national-professional catalog entries. This is a targeted provider-level sweep, not an exhaustive proof that every unfilled qualification has no announced date. Private and Q-Net qualifications have separate audits.",
        "date_cutoff": "2026-11-25",
        "counts": {
            "catalog_non_qnet_national_professional_without_future_or_ongoing_event": len(remaining),
            "visible_non_qnet_national_professional_without_future_or_ongoing_event": len(visible_remaining),
            "checked_missing_at_provider_level": len(checked_names),
            "not_individually_verified_missing": len(unknown),
            "newly_imported_qualification_count_from_this_sweep": imported_count,
            "newly_imported_event_count_from_this_sweep": sum(row["event_count"] for row in source_rows),
            "unfilled_reason_counts": dict(sorted(reason_counts.items())),
        },
        "checked_missing_by_reason": CHECKED,
        "not_individually_verified_missing_names": unknown,
        "imported_sources": source_rows,
        "verification": {
            "source_raw_sha256_all_match": True,
            "source_record_id_duplicate_count": 0,
            "invalid_imported_date_count": 0,
            "foreign_key_violation_count": 0,
            "importer_rerun_note": "All six importers were reapplied once. Source row counts remained 110, 3, 2, 1, 7, 3; unique source record IDs and foreign keys were checked.",
            "representative_searches": checks,
        },
        "caveat": "Published exam plans can change; official source pages and individual booking portals must be rechecked before an application. A missing exact date in this audit is never displayed as proof that an exam does not exist.",
        "specialist_scope": "The imported 대한의학회 dates apply to physician specialists only; dental and Korean-medicine specialist dates remain unverified in the shared catalog name.",
    }
    OUT.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report["counts"], ensure_ascii=False))


if __name__ == "__main__":
    main()
