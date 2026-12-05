"""Import the published KOAS hospital-service coordinator December online exam.

Default operation verifies frozen official sources and the catalog read-only.
Pass --import to write a selected database.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import pathlib
import sqlite3

import bs4

from audit_koas_hospital_202612_agent import (
    AUDIT_PATH, CALENDAR_URL, HOME_URL, ISSUER, NAME, PQI_URL,
    PROFILE_URL, QID, REG, ROOT, parse_calendar,
)
from audit_private_fourth10_20261205_agent import row_value
from build_exam_events import INSERT_EVENT, empty_event, upsert_source


SOURCE_ID = "koas-hospital-2026-12-online-20261206"


def verified_text(source: dict) -> str:
    body = (ROOT / source["raw_path"]).read_bytes()
    if len(body) != source["bytes"] or hashlib.sha256(body).hexdigest() != source["sha256"]:
        raise ValueError(f"Frozen source changed: {source['raw_path']}")
    return body.decode(source["encoding"], errors="replace")


def checked_audit() -> tuple[dict, dict]:
    audit = json.loads(AUDIT_PATH.read_text("utf-8"))
    if (audit["qualification_id"], audit["name"], audit["issuer"],
        audit["registration_number"], audit["issuer_round"]) != (
            QID, NAME, ISSUER, REG, 144):
        raise ValueError("KOAS qualification identity changed")
    if [audit[k]["url"] for k in
        ("home_source", "calendar_source", "profile_source", "pqi_source")] != [
            HOME_URL, CALENDAR_URL, PROFILE_URL, PQI_URL]:
        raise ValueError("Unexpected official source URL")
    home = bs4.BeautifulSoup(verified_text(audit["home_source"]), "html.parser").get_text(" ", strip=True)
    banner = home[home.index("자격시험 시행공고"):]
    if not all(term in banner for term in
               ("2026.12.01 ~ 2026.12.21", "2026.12.25(금)",
                "(144회) 병원서비스코디네이터")):
        raise ValueError("Issuer homepage does not connect this exam to HSC")
    event = parse_calendar(verified_text(audit["calendar_source"]))
    if event != audit["event"]:
        raise ValueError("Frozen official calendar differs from audit")
    profile = bs4.BeautifulSoup(verified_text(audit["profile_source"]), "html.parser").get_text(" ", strip=True)
    if not all(term in profile for term in (NAME, "제2008-0047호", "4지 선다형 객관식 필기시험")):
        raise ValueError("Issuer profile no longer confirms registration and exam phase")
    pqi = bs4.BeautifulSoup(verified_text(audit["pqi_source"]), "html.parser")
    if row_value(pqi, "등록번호") != REG or ISSUER not in row_value(pqi, "자격발급기관"):
        raise ValueError("PQI registration or issuer mismatch")
    proof = audit["pqi_prior_single_grade_annual_over_1000"]
    if proof != {"year": 2010, "grade": "등급없음", "acquirers": 6601}:
        raise ValueError("PQI acquisition threshold evidence changed")
    matched = any(
        (lambda c: len(c) == 7 and c[0] == "2010" and c[1] == proof["grade"]
         and int(c[5].replace(",", "")) == proof["acquirers"])(
             [td.get_text(" ", strip=True) for td in tr.find_all("td", recursive=False)])
        for tr in pqi.select("#grdStatTb tbody tr")
    )
    if not matched:
        raise ValueError("PQI single-grade acquisition row missing")
    return audit, event


def make_event(event: dict) -> dict:
    saved = empty_event(
        f"{SOURCE_ID}:{REG}:2026-12", SOURCE_ID, 12, NAME,
        {"official_row": event["official_row"],
         "online_window_notice": event["online_window_notice"],
         "offline_notice": event["offline_notice"],
         "registration_number": REG, "issuer_round": 144},
    )
    saved.update(
        source_record_id=f"{REG}:144:2026-12",
        source_record_url=CALENDAR_URL,
        qualification_id=QID,
        qualification_type="등록민간자격",
        exam_title="병원서비스코디네이터 제144회 온라인 정기시험",
        exam_kind="온라인 정기시험",
        round_label="제144회 (2026년 12차)",
        phase="written",
        phase_raw="필기",
        schedule_year="2026",
        schedule_year_basis="official_full_date",
        registration_start=event["registration_start"],
        registration_end=event["registration_end"],
        exam_date_raw=f"{event['official_row'][2]}; {event['online_window_notice']}",
        exam_start=event["online_exam_start"],
        exam_end=event["online_exam_end"],
        exam_location="온라인",
        result_date=event["result_date"],
    )
    return saved


def verify_catalog(connection: sqlite3.Connection) -> None:
    row = connection.execute(
        "SELECT name,managing_body,status,registration_number,grade "
        "FROM qualification WHERE id=?", (QID,),
    ).fetchone()
    if row != (NAME, ISSUER, "등록완료", REG, "등급없음"):
        raise ValueError(f"Catalog identity mismatch: {row}")


def import_event(connection: sqlite3.Connection, audit: dict, event: dict) -> None:
    connection.execute("PRAGMA foreign_keys=ON")
    duplicate = connection.execute(
        "SELECT id FROM exam_event WHERE qualification_id=? AND exam_start=? "
        "AND source_id<>?", (QID, event["exam_start"], SOURCE_ID),
    ).fetchone()
    if duplicate:
        raise ValueError(f"Other source already stores the KOAS exam: {duplicate[0]}")
    source = audit["calendar_source"]
    with connection:
        upsert_source(connection, {
            "id": SOURCE_ID,
            "title": "한국서비스진흥협회 2026년 12차 병원서비스코디네이터 온라인 시험일정",
            "provider": ISSUER,
            "source_url": CALENDAR_URL,
            "raw_path": source["raw_path"],
            "retrieved_at_kst": audit["checked_at_kst"],
            "source_modified_at": None,
            "sha256": source["sha256"],
            "rows": 1,
        })
        connection.execute("DELETE FROM exam_event WHERE source_id=?", (SOURCE_ID,))
        connection.execute(INSERT_EVENT, event)
    count = connection.execute(
        "SELECT count(*) FROM exam_event WHERE source_id=?", (SOURCE_ID,),
    ).fetchone()[0]
    if count != 1:
        raise ValueError(f"Expected one KOAS event, found {count}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=pathlib.Path, default=ROOT / "catalog.sqlite3")
    parser.add_argument("--import", dest="do_import", action="store_true")
    args = parser.parse_args()
    audit, schedule = checked_audit()
    event = make_event(schedule)
    if args.do_import:
        with sqlite3.connect(args.database, timeout=30) as connection:
            verify_catalog(connection)
            import_event(connection, audit, event)
    else:
        with sqlite3.connect(f"file:{args.database.resolve()}?mode=ro", uri=True) as connection:
            verify_catalog(connection)
    print(json.dumps({
        "imported": args.do_import, "qualification_id": QID,
        "online_exam_start": event["exam_start"], "online_exam_end": event["exam_end"],
        "result_date": event["result_date"], "pqi_prior_single_grade_acquirers": 6601,
    }, ensure_ascii=True))


if __name__ == "__main__":
    main()
