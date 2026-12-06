"""Split ADT round 2604 so only grades 1–3 receive the official result date.

The individual ADT notice prints an impossible result year (2026-01-08 after
the 2026-12-19 exam). The issuer's 2026 annual schedule explicitly prints
2027-01-08 for ADT grades 1–3. The expert result stays unknown.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sqlite3
from pathlib import Path

from bs4 import BeautifulSoup


ROOT = Path(__file__).resolve().parent
RAW = ROOT / "raw" / "ctce_2026_annual_result_agent.html"
SOURCE_URL = "https://www.ctce.or.kr/examguide/schedule.html"
SHA256 = "f2d642aeccfcbce83fddcdd3a89043cd0f82cfc45f0bb6f1e10d9ed0da295308"
EVENT_ID = "ctce-adt-2026-2604:ADT:regular:2604"
EXPERT_EVENT_ID = "ctce-adt-2026-2604:ADT:expert:2604"
QUALIFICATION_ID = "P:2016-005354"
NOTICE_URL = "https://www.ctce.or.kr/examguide/board.html?bcode=1&bidx=260&boardMode=view"
NOTICE_RAW = ROOT / "raw" / "ctce_adt_2026_2604_notice.html"
NOTICE_SHA256 = "c4d68e17f80cd9ac66b8a1c6ddd0cca32035774e17fe5695a174bb2b1df71f23"
EXPECTED_CELLS = (
    "제2604회", "2026.11.16 ~ 11.23", "2026.12.14",
    "2026.12.19", "2027.01.08",
)


def official_schedule() -> dict[str, str]:
    raw = RAW.read_bytes()
    if hashlib.sha256(raw).hexdigest() != SHA256:
        raise ValueError("Official CTCE annual schedule snapshot changed")
    soup = BeautifulSoup(raw, "html.parser")
    adt_start = next(
        (tr for tr in soup.find_all("tr")
         if "앱창의개발능력" in tr.get_text(" ", strip=True)
         and "(ADT)" in tr.get_text(" ", strip=True)),
        None,
    )
    if adt_start is None:
        raise ValueError("ADT section absent from issuer annual schedule")
    rows = [adt_start, *list(adt_start.find_next_siblings("tr", limit=3))]
    matches = [
        tuple(cell.get_text(" ", strip=True) for cell in row.find_all("td", recursive=False))
        for row in rows
    ]
    if matches[-1] != EXPECTED_CELLS or len(rows) != 4:
        raise ValueError(f"ADT 2604 official annual row changed: {matches[-1] if matches else None}")
    if "1급/2급/3급" not in rows[0].get_text(" ", strip=True):
        raise ValueError("ADT grade scope changed")
    return {
        "registration_start": "2026-11-16",
        "registration_end": "2026-11-23",
        "exam_start": "2026-12-19",
        "result_date": "2027-01-08",
    }


def official_expert_notice() -> None:
    raw = NOTICE_RAW.read_bytes()
    if hashlib.sha256(raw).hexdigest() != NOTICE_SHA256:
        raise ValueError("Official CTCE ADT notice snapshot changed")
    text = BeautifulSoup(raw, "html.parser").get_text(" ", strip=True)
    for phrase in (
        "앱창의개발능력 전문가, 1급, 2급, 3급",
        "제2016-005354호",
        "2026.12.19.",
        "2026년 11월 16일",
        "11월 23일",
        "2026년 01월 08일",
    ):
        if phrase not in text:
            raise ValueError(f"Official ADT notice no longer confirms {phrase}")


def checked_events(
    connection: sqlite3.Connection, schedule: dict[str, str]
) -> tuple[sqlite3.Row, sqlite3.Row | None]:
    connection.row_factory = sqlite3.Row
    identity = connection.execute(
        "SELECT id,name,family,status,registration_number,managing_body "
        "FROM qualification WHERE id=?", (QUALIFICATION_ID,)
    ).fetchone()
    if identity is None or tuple(identity) != (
        QUALIFICATION_ID, "앱창의개발능력(ADT)", "private", "등록완료",
        "2016-005354", "사단법인 창의융합인재교육원",
    ):
        raise ValueError(f"ADT PQI identity changed: {tuple(identity) if identity else None}")
    event = connection.execute(
        "SELECT * "
        "FROM exam_event WHERE id=?", (EVENT_ID,)
    ).fetchone()
    if event is None:
        raise ValueError("ADT 2604 event is absent")
    if (
        event["source_id"] != "ctce-adt-2026-2604"
        or event["qualification_id"] != QUALIFICATION_ID
        or event["source_record_url"] not in (NOTICE_URL, SOURCE_URL)
        or any(event[key] != schedule[key] for key in (
            "registration_start", "registration_end", "exam_start"))
    ):
        raise ValueError("ADT 2604 event does not match reviewed source dates")
    expert = connection.execute(
        "SELECT * FROM exam_event WHERE id=?", (EXPERT_EVENT_ID,)
    ).fetchone()
    if expert is None:
        if (
            event["result_date"] is not None
            or "전문가" not in event["exam_title"]
            or "1급" not in event["exam_title"]
            or not event["round_label"].startswith("제2604회")
        ):
            raise ValueError("Unsplit ADT event no longer covers expert and grades 1–3")
    else:
        if (
            event["result_date"] != schedule["result_date"]
            or "전문가" in event["exam_title"]
            or "1급" not in event["exam_title"]
            or event["source_record_url"] != SOURCE_URL
            or expert["source_id"] != event["source_id"]
            or expert["qualification_id"] != QUALIFICATION_ID
            or expert["result_date"] is not None
            or expert["source_record_url"] != NOTICE_URL
            or "전문가" not in expert["exam_title"]
            or any(expert[key] != schedule[key] for key in (
                "registration_start", "registration_end", "exam_start"))
        ):
            raise ValueError("Split ADT grade or expert event changed")
    return event, expert


def import_result(connection: sqlite3.Connection) -> int:
    schedule = official_schedule()
    official_expert_notice()
    event, expert = checked_events(connection, schedule)
    if expert is not None:
        return 2
    payload = json.loads(event["raw_payload_json"] or "{}")
    payload.update({
        "grade_scope": "1급, 2급, 3급",
        "result_date": schedule["result_date"],
        "result_source_url": SOURCE_URL,
        "result_source_sha256": SHA256,
        "result_source_note": "Issuer annual table explicitly covers grades 1–3",
    })
    expert_payload = json.loads(event["raw_payload_json"] or "{}")
    expert_payload.update({
        "grade_scope": "전문가",
        "result_date": None,
        "result_source_note": "Expert result year is impossible in the individual notice; no corrected official expert date verified",
    })
    expert_event = dict(event)
    expert_event.update({
        "id": EXPERT_EVENT_ID,
        "source_row": 2,
        "source_record_id": "ADT:expert:2604",
        "source_record_url": NOTICE_URL,
        "exam_title": "제2604회 앱창의개발능력(ADT) 전문가 정기검정",
        "exam_kind": "정기검정, 전문가",
        "round_label": "제2604회 (전문가)",
        "phase_raw": "전문가 검정",
        "result_date": None,
        "raw_payload_json": json.dumps(expert_payload, ensure_ascii=False, sort_keys=True),
    })
    with connection:
        connection.execute(
            "UPDATE exam_event SET exam_title=?,exam_kind=?,round_label=?,phase_raw=?,"
            "result_date=?,source_record_url=?,raw_payload_json=? WHERE id=?",
            ("제2604회 앱창의개발능력(ADT) 1급, 2급, 3급 정기검정",
             "정기검정, 1급, 2급, 3급", "제2604회 (1급, 2급, 3급)",
             "1급, 2급, 3급 검정", schedule["result_date"], SOURCE_URL,
             json.dumps(payload, ensure_ascii=False, sort_keys=True), EVENT_ID),
        )
        columns = list(expert_event)
        connection.execute(
            f"INSERT INTO exam_event ({','.join(columns)}) VALUES ({','.join('?' for _ in columns)})",
            tuple(expert_event[column] for column in columns),
        )
    return 2


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, default=ROOT / "catalog.sqlite3")
    parser.add_argument("--import", dest="do_import", action="store_true")
    args = parser.parse_args()
    schedule = official_schedule()
    official_expert_notice()
    with sqlite3.connect(args.database, timeout=30) as connection:
        checked_events(connection, schedule)
        if args.do_import:
            import_result(connection)
    print(json.dumps({"imported": args.do_import, "grade_event_id": EVENT_ID,
                      "grade_result_date": schedule["result_date"],
                      "expert_event_id": EXPERT_EVENT_ID,
                      "expert_result_date": None, "source": SOURCE_URL}))


if __name__ == "__main__":
    main()
