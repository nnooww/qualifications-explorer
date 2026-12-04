"""Audit KCA's 2026 fourth practical exam and optionally import its result dates.

The practical exam is already past on 2026-12-05; only the result announcement
remains in the future. Run without ``--import`` to validate evidence and write
an audit, or use ``--import`` after review. Never shift exam dates forward.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

from pypdf import PdfReader

from build_exam_events import INSERT_EVENT, empty_event, upsert_source


ROOT = Path(__file__).resolve().parent
DATABASE = ROOT / "catalog.sqlite3"
AUDIT = ROOT / "audit_kca_2026_dec18_results.json"
KST = timezone(timedelta(hours=9))
ISSUER = "한국방송통신전파진흥원"
SOURCE = {
    "id": "kca-2026-fourth-practical-results",
    "url": "https://ittech.smu.ac.kr/it/community/notice.do?articleNo=762160&attachNo=553624&mode=download",
    "path": ROOT / "raw/kca_2026_ict_plan_official_university_mirror.pdf",
    "sha256": "14f7fc05e767870de65a1ebb9b34d14a173cecc2c9b470cafe82728018442f22",
}
STATS_PAGE = {
    "url": "https://www.cq.or.kr/qh_quagm15_001.do",
    "endpoint": "https://www.cq.or.kr/qh_cusgm12_004.do",
    "path": ROOT / "raw/kca_2026_acquisition_stats_page.html",
    "sha256": "9e768eae82f2bbc080f9f4dae42ac39557b0ed16cf5f16afa18efbd58cc5444b",
}
YEARBOOK = {
    "url": "https://www.hrdkorea.or.kr/7/5/5/8/2?k=55308&pageNo=&searchText=&searchType=",
    "download_endpoint": "https://www.hrdkorea.or.kr/cms/download/downloadFile2.hrd",
    "download_attachment_id": "MjA3MTI0NQ==",
    "path": ROOT / "raw/hrdkorea_2025_national_technical_statistics_yearbook.pdf",
    "sha256": "72682a14bd363afdf0cb513929aa384e6f2fd3f564de2ba554f0e97c990be8f3",
}
QUALIFICATIONS = (
    {
        "id": "LAW2026:377", "name": "정보보안기사", "category_code": "10",
        "pass_column": "co2", "sum_2022_2025": 3088,
        "path": ROOT / "raw/kca_2026_acquisition_stats_security.json",
        "sha256": "0e446e0656d434e39a6b1a5d70ca0986fb0defd0989e80873252472c7ac6f7de",
        "pdf_subject_row": "정보보안기사·산업기사",
        "yearbook_page": 142, "yearbook_stem": "정보보안", "cumulative_acquired_2024": 5589,
    },
    {
        "id": "LAW2026:389", "name": "정보통신기사", "category_code": "7",
        "pass_column": "co2", "sum_2022_2025": 2858,
        "path": ROOT / "raw/kca_2026_acquisition_stats_information.json",
        "sha256": "2c0b79692e75edd6662f0899e8194dfda3add2aa1a2cb5ad802a5f3b7c76fb3f",
        "pdf_subject_row": "정보통신기사·산업기사",
        "yearbook_page": 144, "yearbook_stem": "정보통신", "cumulative_acquired_2024": 21683,
    },
    {
        "id": "LAW2026:382", "name": "무선설비기사", "category_code": "2",
        "pass_column": "co1", "sum_2022_2025": 1176,
        "path": ROOT / "raw/kca_2026_acquisition_stats_wireless.json",
        "sha256": "7351b31fdae3a2d5463d48ccc59918a1ddffd690b8b19dd7803dfb59bb8a9a1a",
        "pdf_subject_row": "무선설비기사·산업기사",
        "yearbook_page": 143, "yearbook_stem": "무선설비", "cumulative_acquired_2024": 39599,
    },
)


def verified_bytes(path: Path, expected_sha: str) -> bytes:
    raw = path.read_bytes()
    observed = hashlib.sha256(raw).hexdigest()
    if observed != expected_sha:
        raise ValueError(f"Evidence SHA-256 changed: {path.name}: {observed}")
    return raw


def verify_official_plan() -> None:
    raw = verified_bytes(SOURCE["path"], SOURCE["sha256"])
    if not raw.startswith(b"%PDF-"):
        raise ValueError("KCA annual plan is no longer a PDF")
    # This is a one-page, image-only PDF. Dates and subject dots were read
    # visually from the archived page and transcribed in the audit below.


def official_final_pass_counts() -> dict[str, dict]:
    page = verified_bytes(STATS_PAGE["path"], STATS_PAGE["sha256"]).decode("utf-8")
    if "종목별 합격 현황" not in page:
        raise ValueError("KCA official statistical heading changed")
    # The site's own JavaScript maps these JSON columns to article grades.
    for snippet in ('searchCnd1 == "10"', 'searchCnd1 == "7"',
                    'new RegExp("[268]")', 'item.기사 = item.co2', 'item.기사 = item.co1'):
        if snippet not in page:
            raise ValueError(f"KCA statistical grade mapping changed: {snippet}")
    results = {}
    for item in QUALIFICATIONS:
        data = json.loads(verified_bytes(item["path"], item["sha256"]))["resultSVO"]
        if data["searchCnd1"] != item["category_code"]:
            raise ValueError(f"KCA statistical category changed: {item['name']}")
        rows = data["resultList"]
        years = [row["athrzYear"] for row in rows]
        if years != ["2022", "2023", "2024", "2025"]:
            raise ValueError(f"KCA statistical years changed: {item['name']}: {years}")
        counts = {row["athrzYear"]: row[item["pass_column"]] for row in rows}
        total = sum(counts.values())
        if total != item["sum_2022_2025"] or total <= 1000:
            raise ValueError(f"Official final-pass threshold not verified: {item['name']}: {total}")
        results[item["id"]] = {"final_passes_by_year": counts, "four_year_sum": total}
    return results


def official_cumulative_acquisitions() -> dict[str, dict]:
    verified_bytes(YEARBOOK["path"], YEARBOOK["sha256"])
    reader = PdfReader(YEARBOOK["path"])
    results = {}
    for item in QUALIFICATIONS:
        text = reader.pages[item["yearbook_page"] - 1].extract_text()
        if not all(term in text for term in ("자격", "취득자", "현황")):
            raise ValueError(f"Yearbook acquisition column missing: {item['name']}")
        match = re.search(rf"^{re.escape(item['yearbook_stem'])} 소계 전체 [^\n]+$", text, re.MULTILINE)
        if not match:
            raise ValueError(f"Yearbook article-grade total row missing: {item['name']}")
        total = int(match.group(0).split()[-1].replace(",", ""))
        if total != item["cumulative_acquired_2024"] or total <= 1000:
            raise ValueError(f"Official cumulative acquisition threshold not verified: {item['name']}: {total}")
        results[item["id"]] = {
            "pdf_page": item["yearbook_page"], "article_grade_row": match.group(0),
            "cumulative_acquired_through_2024": total,
        }
    return results


def build_events() -> list[dict]:
    verify_official_plan()
    official_cumulative_acquisitions()
    official_final_pass_counts()
    events = []
    for row_number, item in enumerate(QUALIFICATIONS, start=1):
        event = empty_event(
            f"{SOURCE['id']}:{row_number}", SOURCE["id"], row_number,
            item["name"],
            {"document": "2026년도 ICT 분야 자격검정 시행 안내",
             "subject_row": item["pdf_subject_row"], "fourth_round_dot": True,
             "date_row": "국가기술자격, 제4회, 실기시험"},
        )
        event.update(
            source_record_id=f"KCA-2026-4-{item['id']}",
            source_record_url=SOURCE["url"],
            qualification_id=item["id"],
            qualification_type="국가기술자격",
            exam_title=f"2026년 제4회 {item['name']} 실기시험",
            exam_kind="정기검정",
            round_label="제4회",
            phase="practical",
            phase_raw="실기",
            schedule_year="2026",
            schedule_year_basis="kca_official_2026_ict_plan",
            registration_start="2026-10-19",
            registration_end="2026-10-22",
            online_registration_raw="10.19(월)~10.22(목)",
            online_registration_start="2026-10-19",
            online_registration_end="2026-10-22",
            exam_date_raw="11.14(토)~11.29(일)",
            exam_start="2026-11-14",
            exam_end="2026-11-29",
            result_date="2026-12-18",
        )
        events.append(event)
    return events


def verify_catalog(connection: sqlite3.Connection, events: list[dict]) -> None:
    for event in events:
        identity = connection.execute(
            "SELECT id,name,family FROM qualification WHERE id=?", (event["qualification_id"],),
        ).fetchone()
        expected = (event["qualification_id"], event["qualification_name"], "national_technical")
        if identity != expected:
            raise ValueError(f"Catalog identity changed: {identity}, expected {expected}")
        duplicate = connection.execute(
            """SELECT id FROM exam_event WHERE qualification_id=? AND exam_start=?
               AND phase='practical' AND round_label=? AND source_id<>?""",
            (event["qualification_id"], event["exam_start"], event["round_label"], SOURCE["id"]),
        ).fetchall()
        if duplicate:
            raise ValueError(f"Same KCA fourth practical exam already stored: {duplicate}")


def import_events(connection: sqlite3.Connection, events: list[dict]) -> dict:
    verify_catalog(connection, events)
    before = connection.execute("SELECT COUNT(*) FROM exam_event").fetchone()[0]
    old = connection.execute("SELECT COUNT(*) FROM exam_event WHERE source_id=?", (SOURCE["id"],)).fetchone()[0]
    with connection:
        upsert_source(connection, {
            "id": SOURCE["id"],
            "title": "한국방송통신전파진흥원 2026년도 ICT 분야 자격검정 시행 안내",
            "provider": ISSUER,
            "source_url": SOURCE["url"],
            "raw_path": str(SOURCE["path"].relative_to(ROOT)).replace("\\", "/"),
            "retrieved_at_kst": datetime.fromtimestamp(SOURCE["path"].stat().st_mtime, KST).isoformat(timespec="seconds"),
            "source_modified_at": None,
            "sha256": SOURCE["sha256"],
            "rows": len(events),
        })
        connection.execute("DELETE FROM exam_event WHERE source_id=?", (SOURCE["id"],))
        connection.executemany(INSERT_EVENT, events)
        if connection.execute("PRAGMA foreign_key_check").fetchall():
            raise ValueError("Foreign-key violation after KCA import")
        after = connection.execute("SELECT COUNT(*) FROM exam_event").fetchone()[0]
        if after != before - old + len(events):
            raise ValueError("Unexpected KCA event count change")
    return {"events_before": before, "events_after": after,
            "replaced_source_events": old, "unrelated_events_unchanged": True}


def write_audit(path: Path, events: list[dict], counts: dict, acquisitions: dict,
                existing: int, imported: bool, outcome: dict | None) -> None:
    path.write_text(json.dumps({
        "checked_at_kst": datetime.now(KST).isoformat(timespec="seconds"),
        "official_schedule": {
            "issuer": ISSUER, "title": "2026년도 ICT 분야 자격검정 시행 안내",
            "url": SOURCE["url"], "hosting_note": "KCA가 작성한 1쪽 PDF를 상명대학교 공지 첨부에서 보관",
            "raw_path": str(SOURCE["path"].relative_to(ROOT)).replace("\\", "/"),
            "sha256": SOURCE["sha256"],
            "manual_visual_transcription": {
                "subject_rows": [item["pdf_subject_row"] for item in QUALIFICATIONS],
                "subject_column": "국가기술자격 종목표 제4회 열에 각 행 시행 점 표시",
                "practical_registration": "2026-10-19~2026-10-22",
                "practical_exam": "2026-11-14~2026-11-29",
                "final_result": "2026-12-18",
                "date_table": "국가기술자격 기능장·기사·산업기사·기능사 제4회 행",
            },
        },
        "official_volume_evidence": {
            "url": STATS_PAGE["url"], "json_endpoint": STATS_PAGE["endpoint"],
            "page_raw_path": str(STATS_PAGE["path"].relative_to(ROOT)).replace("\\", "/"),
            "page_sha256": STATS_PAGE["sha256"],
            "metric": "연도별 최종 합격자 수",
            "scope_note": "2022~2025년 합계가 모두 1,000명을 초과한다. 최종 합격자 수를 자격 취득 규모의 근거로 사용하며, 발급 건수 자체와 동일하다고 단정하지 않는다.",
            "qualifications": [
                {"qualification_id": item["id"], "qualification_name": item["name"],
                 "category_code": item["category_code"], "pass_column": item["pass_column"],
                 "raw_path": str(item["path"].relative_to(ROOT)).replace("\\", "/"),
                 "sha256": item["sha256"], **counts[item["id"]]}
                for item in QUALIFICATIONS
            ],
        },
        "official_cumulative_acquisition_evidence": {
            "publisher": "한국산업인력공단",
            "title": "2025년도 국가기술자격 통계연보",
            "publisher_page_url": YEARBOOK["url"],
            "download_endpoint": YEARBOOK["download_endpoint"],
            "download_attachment_id": YEARBOOK["download_attachment_id"],
            "raw_path": str(YEARBOOK["path"].relative_to(ROOT)).replace("\\", "/"),
            "sha256": YEARBOOK["sha256"],
            "table": "검정형 국가기술자격, 기사, 자격 취득자 현황, 소계 전체",
            "scope": "1975년부터 2024년까지 누적",
            "qualifications": [
                {"qualification_id": item["id"], "qualification_name": item["name"],
                 **acquisitions[item["id"]]}
                for item in QUALIFICATIONS
            ],
            "threshold_note": "세 종목 모두 공식 누적 취득자 수 1,000명을 초과함",
        },
        "events": [{key: event[key] for key in (
            "qualification_id", "qualification_name", "qualification_type", "round_label", "phase",
            "registration_start", "registration_end", "exam_start", "exam_end", "result_date",
            "source_record_url",
        )} for event in events],
        "database_source_events_before_run": existing,
        "database_writes_this_run": len(events) if imported else 0,
        "imported_this_run": imported,
        "outcome": outcome,
    }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, default=DATABASE)
    parser.add_argument("--audit-output", type=Path, default=AUDIT)
    parser.add_argument("--import", dest="do_import", action="store_true")
    args = parser.parse_args()
    events = build_events()
    counts = official_final_pass_counts()
    acquisitions = official_cumulative_acquisitions()
    if args.do_import:
        with sqlite3.connect(args.database, timeout=60) as connection:
            connection.execute("PRAGMA foreign_keys=ON")
            outcome = import_events(connection, events)
            existing = outcome["replaced_source_events"]
    else:
        with sqlite3.connect(f"file:{args.database}?mode=ro", uri=True) as connection:
            verify_catalog(connection, events)
            existing = connection.execute(
                "SELECT COUNT(*) FROM exam_event WHERE source_id=?", (SOURCE["id"],),
            ).fetchone()[0]
        outcome = None
    write_audit(args.audit_output, events, counts, acquisitions, existing, args.do_import, outcome)
    print(json.dumps({"imported": args.do_import, "events": len(events), "outcome": outcome}, ensure_ascii=False))


if __name__ == "__main__":
    main()
