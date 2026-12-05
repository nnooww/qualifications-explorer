"""Import two grade-specific KOAS CS-instructor 2026 December online exams.

Default operation is read-only. Pass --import to write a selected database.
"""

from __future__ import annotations

import argparse
import json
import pathlib
import sqlite3

import bs4

from audit_koas_cs_instructor_202612_agent import (
    AUDIT_PATH, ISSUER, NAME, PQI_URL, PROFILES, QID, REG, ROOT,
)
from audit_koas_hospital_202612_agent import CALENDAR_URL, HOME_URL, parse_calendar
from audit_private_fourth10_20261205_agent import row_value
from build_exam_events import INSERT_EVENT, empty_event, upsert_source
from import_koas_hospital_202612_agent import verified_text


SOURCE_ID = "koas-cs-instructor-2026-12-online-20261206"


def checked_audit() -> tuple[dict, dict]:
    audit = json.loads(AUDIT_PATH.read_text("utf-8"))
    if (audit["qualification_id"], audit["name"], audit["issuer"],
        audit["registration_number"], audit["issuer_round"], audit["grades"]) != (
            QID, NAME, ISSUER, REG, 104, ["1급", "2급"]):
        raise ValueError("Wrong CS-instructor qualification identity")
    if [audit[key]["url"] for key in ("home_source", "calendar_source", "pqi_source")] != [
        HOME_URL, CALENDAR_URL, PQI_URL]:
        raise ValueError("Unexpected primary source URLs")
    home = bs4.BeautifulSoup(verified_text(audit["home_source"]), "html.parser").get_text(" ", strip=True)
    banner = home[home.index("자격시험 시행공고"):]
    if not all(x in banner for x in (
            "2026.12.01 ~ 2026.12.21", "2026.12.25(금)",
            "(104회) CS강사 1급", "(104회) CS강사 2급")):
        raise ValueError("KOAS homepage does not identify both grades")
    calendar_html = verified_text(audit["calendar_source"])
    calendar = parse_calendar(calendar_html)
    if calendar != audit["event"]:
        raise ValueError("KOAS calendar differs from audit")
    t = bs4.BeautifulSoup(calendar_html, "html.parser").get_text(" ", strip=True)
    if "CS강사1급" not in t or "CS강사2급" not in t:
        raise ValueError("CS-instructor not named in KOAS calendar")
    for grade, url in PROFILES.items():
        source = audit["profile_sources"][grade]
        if source["url"] != url:
            raise ValueError("Wrong grade profile URL")
        profile = bs4.BeautifulSoup(verified_text(source), "html.parser").get_text(" ", strip=True)
        if not all(x in profile for x in (f"CS강사 {grade}", "제2013-0381호", "객관식 필기시험")):
            raise ValueError(f"Grade {grade} profile mismatch")
    pqi = bs4.BeautifulSoup(verified_text(audit["pqi_source"]), "html.parser")
    if row_value(pqi, "등록번호") != REG or ISSUER not in row_value(pqi, "자격발급기관"):
        raise ValueError("PQI registration or issuer mismatch")
    proof = audit["pqi_prior_single_grade_annual_over_1000"]
    if proof != {"year": 2016, "grade": "2급", "acquirers": 1716}:
        raise ValueError("Insufficient PQI acquisition proof")
    if not any(
        (lambda c: len(c) == 7 and c[0] == "2016" and c[1] == "2급"
         and int(c[5].replace(",", "")) == 1716)(
             [td.get_text(" ", strip=True) for td in tr.find_all("td", recursive=False)])
        for tr in pqi.select("#grdStatTb tbody tr")
    ):
        raise ValueError("PQI single-grade acquisition row missing")
    return audit, calendar


def make_events(calendar: dict) -> list[dict]:
    events = []
    for grade in ("1급", "2급"):
        event = empty_event(
            f"{SOURCE_ID}:{REG}:2026-12:{grade}", SOURCE_ID, 12, NAME,
            {"official_row": calendar["official_row"],
             "online_window_notice": calendar["online_window_notice"],
             "registration_number": REG, "issuer_round": 104, "grade": grade},
        )
        event.update(
            source_record_id=f"{REG}:104:2026-12:{grade}",
            source_record_url=CALENDAR_URL,
            qualification_id=QID,
            qualification_type="등록민간자격",
            exam_title=f"CS강사 {grade} 제104회 온라인 정기시험",
            exam_kind="온라인 정기시험",
            round_label=f"제104회 {grade} (2026년 12차)",
            phase="written",
            phase_raw="필기",
            schedule_year="2026",
            schedule_year_basis="official_full_date",
            registration_start=calendar["registration_start"],
            registration_end=calendar["registration_end"],
            exam_date_raw=f"{calendar['official_row'][2]}; {calendar['online_window_notice']}",
            exam_start=calendar["online_exam_start"],
            exam_end=calendar["online_exam_end"],
            exam_location="온라인",
            result_date=calendar["result_date"],
        )
        events.append(event)
    return events


def verify_catalog(connection: sqlite3.Connection) -> None:
    row = connection.execute(
        "SELECT name,managing_body,status,registration_number,grade "
        "FROM qualification WHERE id=?", (QID,),
    ).fetchone()
    if row != (NAME, ISSUER, "등록완료", REG, "1급,2급"):
        raise ValueError(f"Catalog identity mismatch: {row}")


def import_events(connection: sqlite3.Connection, audit: dict, events: list[dict]) -> None:
    connection.execute("PRAGMA foreign_keys=ON")
    others = connection.execute(
        "SELECT exam_start,round_label FROM exam_event WHERE qualification_id=? "
        "AND source_id<>?", (QID, SOURCE_ID),
    ).fetchall()
    if any(e["exam_start"] == start and e["round_label"] == label
           for start, label in others for e in events):
        raise ValueError("Another source already stores a CS-instructor grade exam")
    source = audit["calendar_source"]
    with connection:
        upsert_source(connection, {
            "id": SOURCE_ID,
            "title": "한국서비스진흥협회 2026년 12차 CS강사 1급·2급 온라인 시험일정",
            "provider": ISSUER,
            "source_url": CALENDAR_URL,
            "raw_path": source["raw_path"],
            "retrieved_at_kst": audit["checked_at_kst"],
            "source_modified_at": None,
            "sha256": source["sha256"],
            "rows": 2,
        })
        connection.execute("DELETE FROM exam_event WHERE source_id=?", (SOURCE_ID,))
        connection.executemany(INSERT_EVENT, events)
    count = connection.execute("SELECT count(*) FROM exam_event WHERE source_id=?", (SOURCE_ID,)).fetchone()[0]
    if count != 2:
        raise ValueError(f"Expected two grade-specific events, found {count}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=pathlib.Path, default=ROOT / "catalog.sqlite3")
    parser.add_argument("--import", dest="do_import", action="store_true")
    args = parser.parse_args()
    audit, calendar = checked_audit()
    events = make_events(calendar)
    if args.do_import:
        with sqlite3.connect(args.database, timeout=30) as connection:
            verify_catalog(connection)
            import_events(connection, audit, events)
    else:
        with sqlite3.connect(f"file:{args.database.resolve()}?mode=ro", uri=True) as connection:
            verify_catalog(connection)
    print(json.dumps({
        "imported": args.do_import, "qualification_id": QID,
        "grade_events": len(events), "exam_start": calendar["online_exam_start"],
        "exam_end": calendar["online_exam_end"], "result_date": calendar["result_date"],
    }, ensure_ascii=True))


if __name__ == "__main__":
    main()
