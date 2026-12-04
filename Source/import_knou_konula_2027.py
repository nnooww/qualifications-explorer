"""Import the 2027 KNOU Prime College / KONULA planned private exams.

The university notice names each qualification offered in three exam rounds.
This importer links only those announced rounds to five active PQI records of
the stated issuing association. Its result dates are expressly tentative.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sqlite3
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from bs4 import BeautifulSoup

from build_exam_events import INSERT_EVENT, empty_event, upsert_source


ROOT = Path(__file__).resolve().parent
HTML = ROOT / "raw" / "knou_konula_2027.html"
CALENDAR_PDF = ROOT / "raw" / "knou_konula_2027_calendar.pdf"
AUDIT = ROOT / "audit_knou_konula_2027.json"
SOURCE_ID = "knou-konula-2027-plan"
SOURCE_URL = "https://biz.knou.ac.kr/bbs/prime/2075/823295/artclView.do"
EXPECTED_SHA256 = "eab2ea920eb88346a7101422b7014a21ee460d84d53faaf6e4a36500dab93f4d"
CALENDAR_PDF_URL = "https://prime.knou.ac.kr/bbs/prime/2075/283842/download.do"
EXPECTED_CALENDAR_PDF_SHA256 = "d2f2afa805542c49f02d9d641f91da658999189dcc537fca865563dd03ae8cfd"
ISSUER = "(사)한국국공립대학평생교육원협의회"
QUALIFICATIONS = {
    "P:2012-0271": ("영어독서지도사", "2012-0271"),
    "P:2019-002141": ("다문화학생상담사", "2019-002141"),
    "P:2014-0468": ("어린이중국어한자지도사", "2014-0468"),
    "P:2014-3306": ("꽃·나무놀이인성교육사", "2014-3306"),
    "P:2008-0074": ("스피치지도사", "2008-0074"),
}
ROUND_QUALIFICATIONS = (
    (("P:2012-0271", None), ("P:2019-002141", "2급"),
     ("P:2014-0468", "1급")),
    (("P:2014-0468", "2급"), ("P:2014-3306", "2급")),
    (("P:2012-0271", None), ("P:2008-0074", "2급"),
     ("P:2019-002141", "2급")),
)
DATE = re.compile(r"2027\.\s*(\d{1,2})\.\s*(\d{1,2})\.\s*\(([월화수목금토일])\)")
PERIOD = re.compile(
    r"2027\.\s*(\d{1,2})\.\s*(\d{1,2})\.\s*~\s*(\d{1,2})\.\s*(\d{1,2})\."
)
WEEKDAYS = "월화수목금토일"


def official_tables() -> list[list[list[str]]]:
    raw = HTML.read_bytes()
    if hashlib.sha256(raw).hexdigest() != EXPECTED_SHA256:
        raise ValueError("KNOU 2027 notice HTML changed; inspect its dates before import")
    soup = BeautifulSoup(raw.decode("utf-8"), "html.parser")
    heading = soup.find(string=lambda value: value and
                        "2027. 민간자격시험 일정 안내" in value)
    if heading is None:
        raise ValueError("Unexpected KNOU notice")
    tables = [[[cell.get_text(" ", strip=True) for cell in tr.find_all(["th", "td"])]
               for tr in table.find_all("tr")]
              for table in soup.find_all("table")]
    if len(tables) != 2 or tables[0][0][0] != "자격명" or tables[1][0][0] != "구분":
        raise ValueError("KNOU 2027 schedule table structure changed")
    return tables


def official_rows() -> list[dict]:
    qualifications, schedule = official_tables()
    offered_names = [row[0] for row in qualifications[1:]]
    if offered_names != [
        "꽃·나무놀이인성교육사2급", "다문화학생상담사2급",
        "어린이중국어한자지도사1급", "어린이중국어한자지도사2급",
        "영어독서지도사", "스피치지도사2급",
    ]:
        raise ValueError("KNOU announced qualification names changed")
    by_label = {row[0]: row[1:] for row in schedule[1:]}
    expected_labels = {
        "응시원서 접수 및 응시료 납부", "시험일", "합격자 발표(변동 가능)",
        "프라임칼리지 자격시험 실시 예정 종목",
    }
    if not expected_labels.issubset(by_label):
        raise ValueError("KNOU 2027 schedule fields changed")
    rows = []
    for index, offerings in enumerate(ROUND_QUALIFICATIONS):
        registration_raw = by_label["응시원서 접수 및 응시료 납부"][index]
        registration_match = PERIOD.fullmatch(registration_raw.strip())
        exam_raw = by_label["시험일"][index]
        exam_match = DATE.search(exam_raw)
        result_raw = by_label["합격자 발표(변동 가능)"][index]
        result_match = DATE.search(result_raw)
        if not registration_match or not exam_match or not result_match:
            raise ValueError(f"Missing KNOU 2027 round dates: {index + 1}")
        registration_start = date(2027, int(registration_match[1]), int(registration_match[2]))
        registration_end = date(2027, int(registration_match[3]), int(registration_match[4]))
        exam = date(2027, int(exam_match[1]), int(exam_match[2]))
        result = date(2027, int(result_match[1]), int(result_match[2]))
        if WEEKDAYS[exam.weekday()] != exam_match[3] or WEEKDAYS[result.weekday()] != result_match[3]:
            raise ValueError(f"KNOU 2027 weekday mismatch: {index + 1}")
        if not registration_start <= registration_end < exam < result:
            raise ValueError(f"Impossible KNOU 2027 round date order: {index + 1}")
        offered_text = "".join(by_label["프라임칼리지 자격시험 실시 예정 종목"][index].split())
        for qid, grade in offerings:
            name = QUALIFICATIONS[qid][0]
            if f"{name}{grade or ''}" not in offered_text:
                raise ValueError(f"KNOU 2027 offering changed: {index + 1}, {name}")
            rows.append({
                "round": index + 1, "qualification_id": qid, "grade": grade,
                "registration_start": registration_start.isoformat(),
                "registration_end": registration_end.isoformat(),
                "exam_date": exam.isoformat(), "result_date": result.isoformat(),
                "source_offerings": offered_text,
                "result_tentative": True,
            })
    if len(rows) != 8:
        raise ValueError("Expected eight KNOU 2027 announced offerings")
    return rows


def catalog_identities(connection: sqlite3.Connection) -> dict[str, dict]:
    connection.row_factory = sqlite3.Row
    identities = {}
    for qid, (name, number) in QUALIFICATIONS.items():
        row = connection.execute(
            "SELECT id,name,managing_body,status,registration_number,family,grade "
            "FROM qualification WHERE id=?", (qid,),
        ).fetchone()
        if row is None:
            raise ValueError(f"KNOU PQI record missing: {qid}")
        identity = dict(row)
        if (identity["id"] != qid or identity["name"] != name or
                identity["managing_body"] != ISSUER or
                identity["registration_number"] != number or
                identity["status"] != "등록완료" or identity["family"] != "private"):
            raise ValueError(f"KNOU PQI identity changed: {identity}")
        identities[qid] = identity
    return identities


def build_events(rows: list[dict], identities: dict[str, dict]) -> list[dict]:
    events = []
    for source_row, row in enumerate(rows, start=1):
        identity = identities[row["qualification_id"]]
        event = empty_event(
            f"{SOURCE_ID}:{row['round']}:{identity['registration_number']}",
            SOURCE_ID, source_row, identity["name"], row,
        )
        event.update(
            source_record_id=f"round:{row['round']}:{identity['registration_number']}",
            source_record_url=SOURCE_URL,
            qualification_id=identity["id"],
            qualification_type="등록민간자격",
            exam_title=f"2027년 프라임칼리지 {identity['name']}{row['grade'] or ''} 시험(예정)",
            exam_kind="출석시험(예정)",
            round_label=f"{row['round']}차",
            phase="unspecified",
            phase_raw="출석시험",
            schedule_year="2027",
            schedule_year_basis="official_tentative_announcement",
            registration_start=row["registration_start"],
            registration_end=row["registration_end"],
            online_registration_raw=f"{row['registration_start']} ~ {row['registration_end']}",
            online_registration_start=row["registration_start"],
            online_registration_end=row["registration_end"],
            exam_date_raw=row["exam_date"],
            exam_start=row["exam_date"],
            exam_end=row["exam_date"],
            exam_location="방송대 대학로 본부 열린관(서울)",
            result_date=row["result_date"],
        )
        events.append(event)
    return events


def import_events(connection: sqlite3.Connection, events: list[dict]) -> None:
    source = {
        "id": SOURCE_ID,
        "title": "2027년 한국국공립대학평생교육원협의회 민간자격시험 일정(예정)",
        "provider": "한국방송통신대학교 프라임칼리지",
        "source_url": SOURCE_URL,
        "raw_path": str(HTML.relative_to(ROOT)).replace("\\", "/"),
        "retrieved_at_kst": datetime.now(timezone(timedelta(hours=9))).isoformat(timespec="seconds"),
        "source_modified_at": "2026-11-24",
        "sha256": EXPECTED_SHA256,
        "rows": len(events),
    }
    connection.execute("PRAGMA foreign_keys = ON")
    with connection:
        upsert_source(connection, source)
        connection.execute("DELETE FROM exam_event WHERE source_id=?", (SOURCE_ID,))
        connection.executemany(INSERT_EVENT, events)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, default=ROOT / "catalog.sqlite3")
    parser.add_argument("--audit-output", type=Path, default=AUDIT)
    parser.add_argument("--import", dest="do_import", action="store_true")
    args = parser.parse_args()
    rows = official_rows()
    with sqlite3.connect(args.database, timeout=30) as connection:
        identities = catalog_identities(connection)
        events = build_events(rows, identities)
        if args.do_import:
            import_events(connection, events)
        stored_events = connection.execute(
            "SELECT COUNT(*) FROM exam_event WHERE source_id=?", (SOURCE_ID,)
        ).fetchone()[0]
    args.audit_output.write_text(json.dumps({
        "source_url": SOURCE_URL,
        "source_sha256": EXPECTED_SHA256,
        "calendar_pdf_url": CALENDAR_PDF_URL,
        "calendar_pdf_path": str(CALENDAR_PDF.relative_to(ROOT)).replace("\\", "/"),
        "calendar_pdf_sha256": EXPECTED_CALENDAR_PDF_SHA256,
        "calendar_scope": "협의회 공통 시험일 4회는 회원교 신청이 전제이며, 아래 8건은 방송대 프라임칼리지가 종목별로 명시한 시행 예정 회차만 연결했습니다.",
        "source_modified_at": "2026-11-24",
        "tentative": True,
        "database_event_count_after_run": stored_events,
        "database_writes_this_run": len(events) if args.do_import else 0,
        "qualifications": list(identities),
        "events": [{key: event[key] for key in (
            "qualification_id", "exam_title", "registration_start",
            "registration_end", "exam_start", "result_date",
        )} for event in events],
    }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"imported_this_run": args.do_import,
                      "database_event_count_after_run": stored_events,
                      "database_writes_this_run": len(events) if args.do_import else 0,
                      "qualifications": len(identities), "events": len(events),
                      "tentative": True}))


if __name__ == "__main__":
    main()
