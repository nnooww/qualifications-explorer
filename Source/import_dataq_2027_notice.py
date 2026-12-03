"""Import the 2027 K-DATA qualification schedule from its official notice.

The notice is three JPG pages, published on 2026-11-27. Its tables were
transcribed by hand only after saving the original image bytes. This importer
refuses to run when any page differs from the reviewed SHA-256 digest.

    python import_dataq_2027_notice.py           # review audit, no DB mutation
    python import_dataq_2027_notice.py --import  # write exam rows and two results
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sqlite3
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from build_exam_events import INSERT_EVENT, empty_event, upsert_source


ROOT = Path(__file__).resolve().parent
DB = ROOT / "catalog.sqlite3"
AUDIT = ROOT / "audit_dataq_2027_notice.json"
MANIFEST = ROOT / "dataq_2027_notice_manifest.json"
SOURCE_ID = "dataq-2027-official-notice"
SOURCE_URL = (
    "https://www.dataq.or.kr/www/board/view.do?"
    "bbsKey=eyJiYnNhdHRyU2VxIjoxLCJiYnNTZXEiOjU4ODA2NH0%3D&boardKind=notice"
)
PAGES = {
    1: ("raw/dataq_2027_notice_page1.jpg", "47dcd38b4b5a4b68f14954fd309537ad291f3250b87e7b64d93481937a954c89"),
    2: ("raw/dataq_2027_notice_page2.jpg", "654bf8922db6a7c0e359bb351c0a15a1355ccbda95994e9c29f6faa786863da4"),
    3: ("raw/dataq_2027_notice_page3.jpg", "2424dba419abea26618fc4106dce7ba927ddb9ccbeccf8939dec8ef1b92e90e4"),
}
QUALIFICATIONS = {
    "SQLP": ("P:2011-0771", "SQL", "SQL 전문가(SQLP)", "전문가"),
    "SQLD": ("P:2011-0771", "SQL", "SQL 개발자(SQLD)", "개발자"),
    "ADP": ("P:2014-1112", "데이터분석", "데이터 분석 전문가(ADP)", "전문가"),
    "ADsP": ("P:2014-1112", "데이터분석", "데이터 분석 준전문가(ADsP)", "준전문가"),
    "DAP": ("P:2008-0307", "데이터아키텍처", "데이터아키텍처 전문가(DAP)", "전문가"),
    "DAsP": ("P:2008-0307", "데이터아키텍처", "데이터아키텍처 준전문가(DAsP)", "준전문가"),
}

# (code, round, phase, registration start/end, exam, result, image page)
# Every date is from the image headed "2027년 데이터 자격검정 시행계획".
SCHEDULE = (
    ("ADP", 38, "written", "2027-01-25", "2027-01-29", "2027-02-27", "2027-03-26", 1),
    ("ADP", 38, "practical", "2027-03-22", "2027-03-26", "2027-04-24", "2027-05-21", 1),
    ("ADP", 39, "written", "2027-07-12", "2027-07-16", "2027-08-14", "2027-09-10", 1),
    ("ADP", 39, "practical", "2027-09-20", "2027-09-24", "2027-10-23", "2027-11-19", 1),
    ("ADsP", 52, "written", "2027-01-25", "2027-01-29", "2027-02-27", "2027-03-26", 1),
    ("ADsP", 53, "written", "2027-04-12", "2027-04-16", "2027-05-15", "2027-06-11", 1),
    ("ADsP", 54, "written", "2027-07-12", "2027-07-16", "2027-08-14", "2027-09-10", 1),
    ("ADsP", 55, "written", "2027-09-27", "2027-10-01", "2027-10-31", "2027-11-26", 1),
    ("SQLP", 56, "written", "2027-02-01", "2027-02-05", "2027-03-13", "2027-04-09", 2),
    ("SQLP", 57, "written", "2027-07-26", "2027-07-30", "2027-08-28", "2027-09-24", 2),
    ("SQLD", 64, "written", "2027-02-01", "2027-02-05", "2027-03-13", "2027-04-09", 2),
    ("SQLD", 65, "written", "2027-04-26", "2027-04-30", "2027-05-29", "2027-06-25", 2),
    ("SQLD", 66, "written", "2027-07-26", "2027-07-30", "2027-08-28", "2027-09-24", 2),
    ("SQLD", 67, "written", "2027-10-12", "2027-10-18", "2027-11-14", "2027-12-10", 2),
    ("DAP", 67, "written", "2027-02-22", "2027-02-26", "2027-03-27", "2027-04-23", 2),
    ("DAP", 68, "written", "2027-08-23", "2027-08-27", "2027-09-25", "2027-10-22", 2),
    ("DAsP", 62, "written", "2027-02-22", "2027-02-26", "2027-03-27", "2027-04-23", 2),
    ("DAsP", 63, "written", "2027-08-23", "2027-08-27", "2027-09-25", "2027-10-22", 2),
)
BIGDATA_RESULTS = {
    14: ("moel-2027-non-qnet-plan:122", "2027-06-26", "2027-07-16"),
    15: ("moel-2027-non-qnet-plan:124", "2027-11-27", "2027-12-17"),
}


def verify_images() -> str:
    """Return an aggregate digest only after all three original JPGs match."""
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    if (manifest["official_notice"] != SOURCE_URL or manifest["published_on"] != "2026-11-27"
            or [(item["page"], item["path"], item["sha256"])
                for item in manifest["pages"]]
            != [(page, *details) for page, details in PAGES.items()]):
        raise ValueError("K-DATA notice manifest differs from reviewed source")
    combined = hashlib.sha256()
    for page, (relative_path, expected) in PAGES.items():
        path = ROOT / relative_path
        payload = path.read_bytes()
        actual = hashlib.sha256(payload).hexdigest()
        if actual != expected or not payload.startswith(b"\xff\xd8\xff"):
            raise ValueError(f"Official K-DATA page {page} changed: {actual}")
        combined.update(payload)
    return combined.hexdigest()


def check_catalog(connection: sqlite3.Connection) -> None:
    for identifier, name in {(row[0], row[1]) for row in QUALIFICATIONS.values()}:
        found = connection.execute(
            "SELECT id,name,family,managing_body,status FROM qualification WHERE id=?",
            (identifier,),
        ).fetchone()
        if (found is None or found["name"] != name or found["family"] != "private"
                or found["status"] != "등록완료"
                or "한국데이터산업진흥원" not in (found["managing_body"] or "")):
            raise ValueError(f"K-DATA catalog identity changed for {identifier}: {dict(found) if found else None}")
    found = connection.execute(
        "SELECT id,name,family,grade FROM qualification WHERE id='LAW2026:368'"
    ).fetchone()
    if (found is None or found["name"] != "빅데이터분석기사"
            or found["family"] != "national_technical" or found["grade"] != "기사"):
        raise ValueError("Big-data analyst catalog identity changed")


def build_events() -> list[dict]:
    events = []
    for line, (code, round_no, phase, reg_start, reg_end, exam_day, result_day, page) in enumerate(SCHEDULE, 1):
        identifier, _catalog_name, exam_name, grade = QUALIFICATIONS[code]
        if not (date.fromisoformat(reg_start) <= date.fromisoformat(reg_end)
                < date.fromisoformat(exam_day) <= date.fromisoformat(result_day)):
            raise ValueError(f"Impossible K-DATA date order: {code} #{round_no} {phase}")
        expected_weekday = 6 if (code, round_no) in {("ADsP", 55), ("SQLD", 67)} else 5
        if (date.fromisoformat(exam_day).year != 2027
                or date.fromisoformat(exam_day).weekday() != expected_weekday):
            raise ValueError(f"Unexpected K-DATA exam date or weekday: {code} #{round_no}")
        raw = {
            "source": SOURCE_URL,
            "page": page,
            "page_sha256": PAGES[page][1],
            "code": code,
            "grade": grade,
            "round": round_no,
            "phase": phase,
            "registration": [reg_start, reg_end],
            "exam": exam_day,
            "result": result_day,
            "transcription": "official JPEG table reviewed 2026-12-03",
        }
        event = empty_event(
            f"{SOURCE_ID}:{code}:{round_no}:{phase}", SOURCE_ID, line, exam_name, raw,
        )
        event.update(
            source_record_id=f"image:{page}:{code}:{round_no}:{phase}",
            source_record_url=SOURCE_URL,
            qualification_id=identifier,
            qualification_type="민간자격",
            exam_title=f"2027년 {exam_name} 제{round_no}회" + (" 실기" if phase == "practical" else ""),
            exam_kind="데이터자격검정",
            round_label=f"제{round_no}회",
            phase=phase,
            phase_raw="실기" if phase == "practical" else "필기",
            schedule_year="2027",
            schedule_year_basis="official_announcement",
            registration_start=reg_start,
            registration_end=reg_end,
            online_registration_raw=f"{reg_start} ~ {reg_end}",
            online_registration_start=reg_start,
            online_registration_end=reg_end,
            exam_date_raw=exam_day,
            exam_start=exam_day,
            exam_end=exam_day,
            exam_start_time="10:00",
            result_date=result_day,
        )
        events.append(event)
    if len(events) != 18 or len({event["id"] for event in events}) != 18:
        raise ValueError("Expected 18 unique 2027 SQL, analysis and architecture events")
    return events


def bigdata_updates(connection: sqlite3.Connection) -> list[tuple[str, str, str, str]]:
    updates = []
    for round_no, (identifier, exam_day, result_day) in BIGDATA_RESULTS.items():
        row = connection.execute(
            "SELECT id,source_id,qualification_id,phase,round_label,exam_start,"
            "result_date,source_record_url,raw_payload_json FROM exam_event WHERE id=?",
            (identifier,),
        ).fetchone()
        if (row is None or row["source_id"] != "moel-2027-non-qnet-plan"
                or row["qualification_id"] != "LAW2026:368"
                or row["phase"] != "practical" or row["round_label"] != f"제{round_no}회"
                or row["exam_start"] != exam_day or row["result_date"] not in (None, result_day)):
            raise ValueError(f"MOEL big-data event changed; review round {round_no}")
        raw = json.loads(row["raw_payload_json"])
        raw.setdefault("moel_original_source_record_url", row["source_record_url"])
        raw["kdata_2027_result_confirmation"] = {
            "official_notice": SOURCE_URL,
            "image_page": 1,
            "image_sha256": PAGES[1][1],
            "result_date": result_day,
            "note": "The MOEL plan prints '26 for this final result; K-DATA's signed 2027 notice confirms the year.",
        }
        updates.append((result_day, SOURCE_URL, json.dumps(raw, ensure_ascii=False, sort_keys=True), identifier))
    return updates


def import_events(connection: sqlite3.Connection, events: list[dict], aggregate_sha256: str) -> None:
    if aggregate_sha256 != verify_images():
        raise ValueError("K-DATA image bundle changed since the audit")
    check_catalog(connection)
    updates = bigdata_updates(connection)
    connection.execute("PRAGMA foreign_keys = ON")
    source = {
        "id": SOURCE_ID,
        "title": "2027년 데이터 자격검정 시행계획",
        "provider": "한국데이터산업진흥원",
        "source_url": SOURCE_URL,
        "raw_path": str(MANIFEST.relative_to(ROOT)).replace("\\", "/"),
        "retrieved_at_kst": datetime.now(timezone(timedelta(hours=9))).isoformat(timespec="seconds"),
        "source_modified_at": "2026-11-27",
        "sha256": hashlib.sha256(MANIFEST.read_bytes()).hexdigest(),
        "rows": 22,
    }
    with connection:
        upsert_source(connection, source)
        connection.execute("DELETE FROM exam_event WHERE source_id=?", (SOURCE_ID,))
        connection.executemany(INSERT_EVENT, events)
        for result_day, url, payload_json, identifier in updates:
            changed = connection.execute(
                "UPDATE exam_event SET result_date=?,source_record_url=?,raw_payload_json=? WHERE id=?",
                (result_day, url, payload_json, identifier),
            ).rowcount
            if changed != 1:
                raise RuntimeError(f"Big-data result event changed concurrently: {identifier}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, default=DB)
    parser.add_argument("--audit-output", type=Path, default=AUDIT)
    parser.add_argument("--import", dest="do_import", action="store_true")
    args = parser.parse_args()

    digest = verify_images()
    events = build_events()
    with sqlite3.connect(args.database, timeout=30) as connection:
        connection.row_factory = sqlite3.Row
        check_catalog(connection)
        bigdata_updates(connection)
        if args.do_import:
            import_events(connection, events, digest)

    audit = {
        "source_url": SOURCE_URL,
        "published_on": "2026-11-27",
        "pages": {number: {"path": path, "sha256": sha} for number, (path, sha) in PAGES.items()},
        "combined_sha256": digest,
        "event_count": len(events),
        "bigdata_result_updates": {round_no: result for round_no, (_, _, result) in BIGDATA_RESULTS.items()},
        "events": [{key: event[key] for key in (
            "id", "qualification_id", "qualification_name", "round_label", "phase",
            "registration_start", "registration_end", "exam_start", "result_date",
        )} for event in events],
        "imported": args.do_import,
    }
    args.audit_output.write_text(json.dumps(audit, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"imported": args.do_import, "events": len(events), "bigdata_results": 2}, ensure_ascii=False))


if __name__ == "__main__":
    main()
