"""Validate frozen ToKL January 2027 issuer and PQI source pages."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path
import re

from bs4 import BeautifulSoup


ROOT = Path(__file__).resolve().parent
AUDIT = ROOT / "audit_tokl_jan2027_20261206_agent.json"
QID = "P:2008-0282"
ISSUER = "재단법인 한국언어문화연구원"
SCHEDULE_URL = "https://www.tokl.or.kr/receipt/schedule"
RECEIPT_URL = "https://www.tokl.or.kr/receipt/Treceipt"
PQI_URL = "https://www.pqi.or.kr/inf/qul/infQulBasDetail.do?qulId=450"
SOURCES = {
    "issuer_schedule": ("raw/tokl_jan2027_schedule_20261206_agent.html", SCHEDULE_URL),
    "issuer_receipt": ("raw/tokl_jan2027_receipt_20261206_agent.html", RECEIPT_URL),
    "pqi_registration": ("raw/tokl_jan2027_pqi_20261206_agent.html", PQI_URL),
}
EXPECTED = [
    {
        "round_label": "상설 강남센터 1.2(토) 10시",
        "exam_start": "2027-01-02",
        "exam_start_time": "10:00",
        "registration_start": "2026-12-04",
        "registration_end": "2026-12-31",
        "result_date": "2027-01-08",
    },
    {
        "round_label": "상설 강남센터 1.3(일) 10시,15시",
        "exam_start": "2027-01-03",
        "exam_start_time": "10:00, 15:00",
        "registration_start": "2026-12-04",
        "registration_end": "2026-12-31",
        "result_date": "2027-01-08",
    },
]


def source_bytes(kind: str) -> bytes:
    return (ROOT / SOURCES[kind][0]).read_bytes()


def source_metadata(kind: str) -> dict:
    body = source_bytes(kind)
    return {
        "url": SOURCES[kind][1],
        "raw_path": SOURCES[kind][0],
        "sha256": hashlib.sha256(body).hexdigest(),
        "bytes": len(body),
        "encoding": "utf-8",
    }


def parse_schedule(body: bytes) -> list[dict]:
    soup = BeautifulSoup(body.decode("utf-8"), "html.parser")
    events = []
    for tr in soup.find_all("tr"):
        cells = [cell.get_text(" ", strip=True) for cell in
                 tr.find_all("td", recursive=False)]
        if len(cells) != 5 or cells[1] != "국어능력인증시험":
            continue
        day = re.fullmatch(r"(\d{4})년 (\d{2})월 (\d{2})일 (토요일|일요일)", cells[2])
        registration = re.fullmatch(r"(\d{4}-\d{2}-\d{2}) ~ (\d{4}-\d{2}-\d{2})",
                                    cells[3])
        if not day or not registration:
            raise ValueError(f"Unexpected official ToKL date row: {cells}")
        date = f"{day[1]}-{day[2]}-{day[3]}"
        if date not in {"2027-01-02", "2027-01-03"}:
            continue
        time = "10:00, 15:00" if "10시,15시" in cells[0] else "10:00"
        events.append({
            "round_label": cells[0], "exam_start": date,
            "exam_start_time": time,
            "registration_start": registration[1],
            "registration_end": registration[2],
            "result_date": cells[4],
        })
    events.sort(key=lambda row: row["exam_start"])
    if events != EXPECTED:
        raise ValueError(f"ToKL January issuer schedule differs: {events}")
    return events


def verify_receipt(body: bytes, events: list[dict]) -> None:
    soup = BeautifulSoup(body.decode("utf-8"), "html.parser")
    for event in events:
        title = soup.find("strong", string=event["round_label"])
        if title is None:
            raise ValueError(f"ToKL receipt card missing: {event['round_label']}")
        table = title.find_parent("table")
        if table is None:
            raise ValueError("ToKL receipt card has no table")
        text = table.get_text(" ", strip=True)
        year, month, day = event["exam_start"].split("-")
        if (f"{year}년 {month}월 {day}일" not in text
                or "2026년 12월 04일 00 : 00" not in text
                or "2026년 12월 31일 23 : 59" not in text
                or "2027년 01월 08일 10 : 00 이후" not in text):
            raise ValueError(f"ToKL receipt card dates differ: {text}")


def verify_pqi(body: bytes) -> None:
    soup = BeautifulSoup(body.decode("utf-8"), "html.parser")
    def value(label: str) -> str:
        for th in soup.find_all("th"):
            if th.get_text(" ", strip=True) == label:
                td = th.find_next_sibling("td")
                if td:
                    return td.get_text(" ", strip=True)
        raise ValueError(f"PQI field missing: {label}")
    if (value("등록번호") != QID[2:]
            or value("자격명").split("(")[0].strip() != "국어능력인증시험"
            or ISSUER not in value("자격발급기관")):
        raise ValueError("ToKL PQI registration/issuer/name mismatch")
    if "www.tokl.or.kr" not in str(soup):
        raise ValueError("PQI does not connect registration to ToKL domain")


def create_audit() -> dict:
    events = parse_schedule(source_bytes("issuer_schedule"))
    verify_receipt(source_bytes("issuer_receipt"), events)
    verify_pqi(source_bytes("pqi_registration"))
    return {
        "checked_at_kst": datetime.now(timezone(timedelta(hours=9))).isoformat(timespec="seconds"),
        "qualification_id": QID,
        "issuer": ISSUER,
        "registration_number": QID[2:],
        "accreditation": "현재 PQI 등록자격; 과거 취득현황의 공인 표시는 현행 상태로 승계하지 않음",
        "sources": {key: source_metadata(key) for key in SOURCES},
        "events": events,
        "existing_database_exam_dates": ["2026-12-05", "2026-12-06", "2026-12-12",
                                          "2026-12-13", "2026-12-19", "2026-12-20",
                                          "2026-12-26", "2026-12-27"],
        "future_events_to_add": 2,
        "scope_note": "Two newly published Gangnam on-site sittings, not a nationwide annual schedule. Separate 10:00 and 15:00 times on January 3 are offered for one published day and kept in one event row, matching the existing ToKL model.",
        "shared_db_modified": False,
    }


def main() -> None:
    audit = create_audit()
    AUDIT.write_text(json.dumps(audit, ensure_ascii=False, indent=2) + "\n",
                     encoding="utf-8")
    print(json.dumps({"audit": str(AUDIT),
                      "exam_dates": [event["exam_start"] for event in audit["events"]]},
                     ensure_ascii=False))


if __name__ == "__main__":
    main()
