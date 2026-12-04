"""Import the remaining official 2026 TESAT and 매경TEST December rounds.

The issuer pages and PQI acquisition evidence are pinned by SHA-256. Run without
--import to validate and audit; the shared catalog changes only with --import.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

from bs4 import BeautifulSoup

from build_exam_events import INSERT_EVENT, empty_event, upsert_source


ROOT = Path(__file__).resolve().parent
DATABASE = ROOT / "catalog.sqlite3"
AUDIT = ROOT / "audit_economics_tests_2026_dec.json"
KST = timezone(timedelta(hours=9))
SOURCE_TESAT = "tesat-general-2026-round110"
SOURCE_MK = "maekyung-2026-round118"
SOURCES = {
    "tesat_round": {
        "url": "https://www.tesat.or.kr/app.frm.general.exam/receipt.regular.step01?INNING=89",
        "raw": "raw/economics_2026_dec_tesat_round110_20261205.html",
        "sha256": "d7a6c4f8ac60ced675b9f62d7c0696b75815a65c577fb4e4835b43a0f931be2c",
    },
    "tesat_pqi": {
        "url": "https://www.pqi.or.kr/inf/qul/infQulBasDetail.do?qulId=825",
        "raw": "raw/economics_2026_dec_tesat_pqi_20261205.html",
        "sha256": "958644f80c6b6fd6658a7dd64e5ff0b5a4e859bd9b3c48a6005b7bdfd35e630a",
    },
    "mk_round": {
        "url": "https://exam.mk.co.kr/view.php?id=mktest_notice&no=1521",
        "raw": "raw/economics_2026_dec_mk_round118_20261205.html",
        "sha256": "48c3b8ff2d7ef7fc44a082c785d5fdff73baaf81bf0a63a710da5301223ce301",
    },
    "mk_adult_pqi": {
        "url": "https://www.pqi.or.kr/inf/qul/infQulBasDetail.do?qulId=1368",
        "raw": "raw/economics_2026_dec_mk_adult_pqi_20261205.html",
        "sha256": "bfd098c0dea4d7e502dc6545c81cce8a3f3ce5ad807cb60de0c8275fd1a8f13a",
    },
    "mk_teen_pqi": {
        "url": "https://www.pqi.or.kr/inf/qul/infQulBasDetail.do?qulId=4852",
        "raw": "raw/economics_2026_dec_mk_teen_pqi_20261205.html",
        "sha256": "8ef2734a960091c266f11f435e97748b724ec516d8e8ed7be34670013e3b0d7a",
    },
}
QUALIFICATIONS = {
    "P:2009-0008": ("경제이해력검증시험TESAT", "한국경제신문", "2009-0008"),
    "P:2009-0342": ("매경TEST", "매일경제신문사", "2009-0342"),
    "P:2012-0277": ("경제·금융이해력인증시험틴매경TEST", "매일경제신문사", "2012-0277"),
}


def checked_soup(label: str) -> BeautifulSoup:
    source = SOURCES[label]
    raw = (ROOT / source["raw"]).read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    if digest != source["sha256"]:
        raise ValueError(f"Official {label} archive SHA-256 changed: {digest}")
    encoding = "euc-kr" if label == "tesat_round" else "utf-8"
    return BeautifulSoup(raw.decode(encoding), "html.parser")


def text_of(label: str) -> str:
    return re.sub(r"\s+", " ", checked_soup(label).get_text(" ", strip=True))


def acquired(label: str, year: str, name: str, issuer: str, number: str) -> int:
    soup = checked_soup(label)
    text = re.sub(r"\s+", " ", soup.get_text(" ", strip=True))
    if not all(value in text for value in (name, issuer, number)):
        raise ValueError(f"PQI identity changed for {number}")
    rows = [[cell.get_text(" ", strip=True) for cell in tr.find_all(["td", "th"])]
            for tr in soup.find_all("tr")]
    return sum(int(row[5].replace(",", "")) for row in rows
               if len(row) >= 7 and row[0] == year and row[5].replace(",", "").isdigit())


def validate_sources() -> dict:
    tesat = text_of("tesat_round")
    if not all(value in tesat for value in (
        "제110회 TESAT 시험 안내",
        "시험일 2026년 12월 19일(토) 오전 10시 00분",
        "접수기간 2026년 11월 10일(00시) ~ 12월 07일(24시)",
        "성적표 출력 2026년 12월 24일(15시)",
    )):
        raise ValueError("TESAT 110 official round dates changed")
    mk = text_of("mk_round")
    if not all(value in mk for value in (
        "<제118회 매경TEST 및 제55회 틴매경TEST 접수 안내>",
        "시험일: 2026년 12월 5일(토) 오전 10시",
        "정기시험 접수 기간: 2026년 10월 26일(월) 오전 9시 ~ 2026년 11월 23일(월) 자정(24시)",
        "성적 발표: 2026년 12월 11일 (금) 오전 10시",
    )):
        raise ValueError("MK 118/55 official round dates changed")
    counts = {
        "tesat_2020": acquired("tesat_pqi", "2020", *QUALIFICATIONS["P:2009-0008"]),
        "mk_adult_2025": acquired("mk_adult_pqi", "2025", *QUALIFICATIONS["P:2009-0342"]),
        "mk_teen_2025": acquired("mk_teen_pqi", "2025", *QUALIFICATIONS["P:2012-0277"]),
        "mk_teen_2024": acquired("mk_teen_pqi", "2024", *QUALIFICATIONS["P:2012-0277"]),
    }
    if (counts["tesat_2020"] < 1000 or counts["mk_adult_2025"] < 1000
            or counts["mk_teen_2025"] + counts["mk_teen_2024"] < 1000):
        raise ValueError(f"PQI acquisition threshold not met: {counts}")
    return counts


def build_events() -> dict[str, list[dict]]:
    evidence = validate_sources()
    specs = (
        (SOURCE_TESAT, "P:2009-0008", 110, "2026-11-10", "2026-12-07",
         "2026-12-19", "2026-12-24", "tesat_round", "성적표 출력"),
        (SOURCE_MK, "P:2009-0342", 118, "2026-10-26", "2026-11-23",
         "2026-12-05", "2026-12-11", "mk_round", "성적 발표"),
        (SOURCE_MK, "P:2012-0277", 55, "2026-10-26", "2026-11-23",
         "2026-12-05", "2026-12-11", "mk_round", "성적 발표"),
    )
    grouped = {SOURCE_TESAT: [], SOURCE_MK: []}
    for source_id, qid, round_number, reg_start, reg_end, exam, result, label, result_label in specs:
        name, _, number = QUALIFICATIONS[qid]
        event = empty_event(
            f"{source_id}:{number}:{round_number}", source_id,
            len(grouped[source_id]) + 1, name,
            {"official_notice_sha256": SOURCES[label]["sha256"],
             "pqi_archive_sha256": SOURCES[{"P:2009-0008": "tesat_pqi",
                "P:2009-0342": "mk_adult_pqi", "P:2012-0277": "mk_teen_pqi"}[qid]]["sha256"],
             "result_date_label": result_label, "pqi_acquisition_evidence": evidence},
        )
        event.update(
            source_record_id=f"round:{round_number}:{number}",
            source_record_url=SOURCES[label]["url"],
            qualification_id=qid,
            qualification_type="공인민간자격",
            exam_title=f"2026년 제{round_number}회 {name}",
            exam_kind="정기시험",
            round_label=f"제{round_number}회",
            phase="unspecified",
            phase_raw="시험",
            schedule_year="2026",
            schedule_year_basis="official_issuer_round_notice",
            registration_start=reg_start,
            registration_end=reg_end,
            online_registration_raw=f"{reg_start}~{reg_end}",
            online_registration_start=reg_start,
            online_registration_end=reg_end,
            exam_date_raw=exam,
            exam_start=exam,
            exam_end=exam,
            exam_start_time="10:00",
            result_date=result,
        )
        grouped[source_id].append(event)
    return grouped


def verify_catalog(connection: sqlite3.Connection, grouped: dict[str, list[dict]]) -> None:
    for qid, (name, issuer, number) in QUALIFICATIONS.items():
        row = connection.execute(
            "SELECT family,name,managing_body,status,registration_number FROM qualification WHERE id=?",
            (qid,),
        ).fetchone()
        if row != ("private", name, issuer, "등록완료", number):
            raise ValueError(f"PQI catalog identity changed for {qid}: {row}")
    for events in grouped.values():
        for event in events:
            duplicate = connection.execute(
                """SELECT id FROM exam_event WHERE qualification_id=? AND exam_start=?
                   AND round_label=? AND source_id<>?""",
                (event["qualification_id"], event["exam_start"], event["round_label"], event["source_id"]),
            ).fetchone()
            if duplicate:
                raise ValueError(f"Exam already recorded by another source: {duplicate[0]}")


def import_events(connection: sqlite3.Connection, grouped: dict[str, list[dict]]) -> dict:
    verify_catalog(connection, grouped)
    before = connection.execute("SELECT COUNT(*) FROM exam_event").fetchone()[0]
    old = sum(connection.execute("SELECT COUNT(*) FROM exam_event WHERE source_id=?", (sid,)).fetchone()[0]
              for sid in grouped)
    with connection:
        for source_id, events in grouped.items():
            label = "tesat_round" if source_id == SOURCE_TESAT else "mk_round"
            source = SOURCES[label]
            raw_path = ROOT / source["raw"]
            upsert_source(connection, {
                "id": source_id,
                "title": ("2026년 제110회 TESAT 시험 안내" if label == "tesat_round"
                          else "제118회 매경TEST 및 제55회 틴매경TEST 접수 안내"),
                "provider": ("한국경제신문" if label == "tesat_round" else "매일경제신문사"),
                "source_url": source["url"],
                "raw_path": source["raw"],
                "retrieved_at_kst": datetime.fromtimestamp(raw_path.stat().st_mtime, KST).isoformat(timespec="seconds"),
                "source_modified_at": ("2026-11-09" if label == "tesat_round" else "2026-10-21"),
                "sha256": source["sha256"],
                "rows": len(events),
            })
            connection.execute("DELETE FROM exam_event WHERE source_id=?", (source_id,))
            connection.executemany(INSERT_EVENT, events)
        if connection.execute("PRAGMA foreign_key_check").fetchall():
            raise ValueError("Foreign-key violation after December economics import")
        after = connection.execute("SELECT COUNT(*) FROM exam_event").fetchone()[0]
        if after != before - old + 3:
            raise ValueError("Unexpected December economics event count")
    return {"events_before": before, "events_after": after, "replaced_source_events": old}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, default=DATABASE)
    parser.add_argument("--audit-output", type=Path, default=AUDIT)
    parser.add_argument("--import", dest="do_import", action="store_true")
    args = parser.parse_args()
    evidence = validate_sources()
    grouped = build_events()
    if args.do_import:
        with sqlite3.connect(args.database, timeout=60) as connection:
            connection.execute("PRAGMA foreign_keys=ON")
            outcome = import_events(connection, grouped)
    else:
        with sqlite3.connect(f"file:{args.database}?mode=ro", uri=True) as connection:
            verify_catalog(connection, grouped)
        outcome = None
    audit = {
        "checked_at_kst": datetime.now(KST).isoformat(timespec="seconds"),
        "official_sources": SOURCES,
        "pqi_acquisition_evidence": evidence,
        "events": [{key: event[key] for key in (
            "id", "qualification_id", "round_label", "registration_start",
            "registration_end", "exam_start", "result_date", "source_record_url",
        )} for events in grouped.values() for event in events],
        "existing_2027_sources_not_modified": [
            "tesat-general-2027", "maekyung-2027"],
        "import_applied": args.do_import,
        "import_outcome": outcome,
    }
    args.audit_output.write_text(json.dumps(audit, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"events": sum(map(len, grouped.values())), "import_applied": args.do_import,
                      "outcome": outcome}, ensure_ascii=False))


if __name__ == "__main__":
    main()
