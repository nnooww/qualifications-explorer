"""Import the 2027 animal health technician exam from MAFRA's official notice."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sqlite3
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import fitz

from build_exam_events import INSERT_EVENT, empty_event, upsert_source


ROOT = Path(__file__).resolve().parent
PDF = ROOT / "raw" / "mafra_animal_health_2027_notice.pdf"
AUDIT = ROOT / "audit_mafra_animal_health_2027.json"
SOURCE_ID = "mafra-animal-health-2027"
SOURCE_URL = "https://www.mafra.go.kr/home/5108/subview.do?enc=Zm5jdDF8QEB8JTJGYmJzJTJGaG9tZSUyRjc5MSUyRmFydGNsVmlldy5kbyUzRg%3D%3D"
PDF_URL = "https://www.mafra.go.kr/bbs/home/791/611658/download.do"
EXPECTED_SHA256 = "7a561feba44a9d43d0fd6281455dafd494237366503f98640ae74dacc39b1c18"
QUALIFICATION_ID = "NP:동물보건사"


def _date(parts: tuple[str, str, str]) -> str:
    return date(*map(int, parts)).isoformat()


def official_row() -> dict:
    raw = PDF.read_bytes()
    if hashlib.sha256(raw).hexdigest() != EXPECTED_SHA256:
        raise ValueError("Official MAFRA PDF changed; review the dates before importing")
    with fitz.open(stream=raw, filetype="pdf") as document:
        if len(document) != 22:
            raise ValueError("Unexpected official notice page count")
        text = re.sub(r"\s+", "", "".join(document[i].get_text() for i in range(4)))
    if "농림축산식품부공고제2026-600호" not in text or "제6회동물보건사" not in text:
        raise ValueError("Unexpected official notice identity")
    exam = re.search(r"시험시행일시:(\d{4})\.(\d{1,2})\.(\d{1,2})\.\(일\)10:00", text)
    registration = re.search(
        r"접수기간:(\d{4})\.(\d{1,2})\.(\d{1,2})\.\(월\)10:00[～~]"
        r"(\d{4})\.(\d{1,2})\.(\d{1,2})\.\(금\)18:00", text,
    )
    result = re.search(r"발표예정일:(\d{4})\.(\d{1,2})\.(\d{1,2})\.\(금\)", text)
    location = re.search(r"시험시행장소□([^○]+)○주소", text)
    if not all((exam, registration, result, location)):
        raise ValueError("Official exam, registration, result, or location field missing")
    row = {
        "exam_date": _date(exam.groups()),
        "registration_start": _date(registration.groups()[:3]),
        "registration_end": _date(registration.groups()[3:]),
        "result_date": _date(result.groups()),
        "location": location.group(1),
    }
    if row != {
        "exam_date": "2027-02-21", "registration_start": "2027-01-11",
        "registration_end": "2027-01-15", "result_date": "2027-02-26",
        "location": "킨텍스(KINTEX)제2전시장",
    }:
        raise ValueError(f"Reviewed official timetable changed: {row}")
    if not (row["registration_end"] < row["exam_date"] < row["result_date"]):
        raise ValueError("Invalid official date sequence")
    return row


def catalog_identity(connection: sqlite3.Connection) -> None:
    identity = connection.execute(
        "SELECT id,name,family,managing_body,status FROM qualification WHERE id=?",
        (QUALIFICATION_ID,),
    ).fetchone()
    if identity != (QUALIFICATION_ID, "동물보건사", "national_professional", "농림축산식품부", None):
        raise ValueError(f"National professional catalog identity changed: {identity}")
    if connection.execute(
        "SELECT 1 FROM exam_event WHERE qualification_id=? AND exam_start=? "
        "AND source_id<>? LIMIT 1", (QUALIFICATION_ID, "2027-02-21", SOURCE_ID),
    ).fetchone():
        raise ValueError("A different source already supplied this exam date")


def build_event(row: dict) -> dict:
    event = empty_event(f"{SOURCE_ID}:1", SOURCE_ID, 1, "동물보건사", row)
    event.update(
        source_record_id="2026-600:exam", source_record_url=PDF_URL,
        qualification_id=QUALIFICATION_ID, qualification_type="국가전문자격",
        exam_title="2027년도 제6회 동물보건사 자격시험",
        exam_kind="국가시험", round_label="제6회",
        phase="written", phase_raw="필기시험",
        schedule_year="2027", schedule_year_basis="official_issuer_notice",
        registration_start=row["registration_start"],
        registration_end=row["registration_end"],
        online_registration_raw="2027-01-11 10:00~2027-01-15 18:00",
        online_registration_start=row["registration_start"],
        online_registration_end=row["registration_end"],
        exam_date_raw="2027.2.21.(일) 10:00~13:50",
        exam_start=row["exam_date"], exam_end=row["exam_date"],
        exam_start_time="10:00", exam_location=row["location"],
        result_date=row["result_date"],
    )
    return event


def import_event(connection: sqlite3.Connection, event: dict) -> None:
    connection.execute("PRAGMA foreign_keys=ON")
    with connection:
        upsert_source(connection, {
            "id": SOURCE_ID,
            "title": "2027년도 제6회 동물보건사 자격시험 시행 공고",
            "provider": "농림축산식품부", "source_url": SOURCE_URL,
            "raw_path": str(PDF.relative_to(ROOT)).replace("\\", "/"),
            "retrieved_at_kst": datetime.now(timezone(timedelta(hours=9))).isoformat(timespec="seconds"),
            "source_modified_at": "2026-11-23", "sha256": EXPECTED_SHA256,
            "rows": 1,
        })
        connection.execute("DELETE FROM exam_event WHERE source_id=?", (SOURCE_ID,))
        connection.execute(INSERT_EVENT, event)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, default=ROOT / "catalog.sqlite3")
    parser.add_argument("--audit-output", type=Path, default=AUDIT)
    parser.add_argument("--import", dest="do_import", action="store_true")
    args = parser.parse_args()
    row = official_row()
    with sqlite3.connect(args.database, timeout=60) as connection:
        catalog_identity(connection)
        event = build_event(row)
        if args.do_import:
            import_event(connection, event)
    args.audit_output.write_text(json.dumps({
        "source_url": SOURCE_URL, "pdf_url": PDF_URL,
        "source_sha256": EXPECTED_SHA256,
        "qualification_id": QUALIFICATION_ID, "row": row,
    }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"imported": args.do_import, "events": 1}))


if __name__ == "__main__":
    main()
