"""Import AIDE 1급 and 2급 dates from the linked official booking JSON."""

from __future__ import annotations

import argparse
import hashlib
import json
import sqlite3
from collections import Counter
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from bs4 import BeautifulSoup

from build_exam_events import INSERT_EVENT, empty_event, upsert_source


ROOT = Path(__file__).resolve().parent
JSON = ROOT / "raw" / "crowdworks_aide_schedule_20261203.json"
ISSUER = ROOT / "raw" / "koraia_aide_schedule_20261203.html"
PQI = ROOT / "raw" / "pqi_aide_acquisition_20261203.html"
AUDIT = ROOT / "audit_aide_2026_2027.json"
SOURCE_ID = "aide-crowdworks-2026-2027"
SOURCE_URL = "https://academy.crowdworks.kr/license?cateSeq=25"
API_URL = ("https://api.academy.crowdworks.kr/v1/user/license/list/25"
           "?pageNo=1&pageSize=9999&orderType=DESC&cateSeq=25&isCourseOrLicense=false")
ISSUER_URL = "https://koraia.org/base_3/mp1/sub4.php?sub=04"
PQI_URL = "https://www.pqi.or.kr/inf/qul/infQulBasDetail.do?qulId=81014"
JSON_SHA256 = "5e07c2cb3b4f007b57b6d00ec5c026be9075240d1f85dba78d2d89d96c212306"
ISSUER_SHA256 = "d7db33101f64d5dc623d756b579214fe34e8296297bda67d07e1fa20c987ff96"
PQI_SHA256 = "36796e96761633446055311e558809cb954e6024425dc042f31d437ec02032ad"
QID = "P:2021-000946"
NAME = "인공지능학습데이터전문가"
EXPECTED_DAYS = ("2026-12-09", "2026-12-12", "2026-12-16",
                 "2026-12-23", "2026-12-30", "2027-01-06")


def _verified_bytes(path: Path, sha256: str) -> bytes:
    raw = path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != sha256:
        raise ValueError(f"Reviewed official source changed: {path.name}")
    return raw


def issuer_link() -> None:
    soup = BeautifulSoup(_verified_bytes(ISSUER, ISSUER_SHA256), "html.parser")
    links = [a.get("href") for a in soup.find_all("a")
             if "AIDE시험 보러가기" in a.get_text(" ", strip=True)]
    if links != [SOURCE_URL] or "인공지능(학습)데이터전문가 1,2급" not in soup.get_text(" ", strip=True):
        raise ValueError("Korea AI Association no longer links this AIDE booking page")


def cumulative_acquisitions() -> int:
    soup = BeautifulSoup(_verified_bytes(PQI, PQI_SHA256), "html.parser")
    text = soup.get_text(" ", strip=True)
    if not all(token in text for token in (NAME, "2021-000946", "사단법인 한국인공지능협회")):
        raise ValueError("PQI AIDE registration identity changed")
    rows = []
    for tr in soup.find_all("tr"):
        cells = [c.get_text(" ", strip=True) for c in
                 tr.find_all(["th", "td"], recursive=False)]
        if len(cells) == 7 and cells[0].isdigit() and cells[1] in ("1급", "2급"):
            rows.append((int(cells[0]), cells[1], int(cells[5].replace(",", ""))))
    if len(rows) != 8 or {year for year, _, _ in rows} != {2022, 2023, 2024, 2025}:
        raise ValueError(f"Unexpected PQI AIDE grade rows: {rows}")
    total = sum(count for _, _, count in rows)
    if total != 21524:
        raise ValueError(f"Reviewed AIDE cumulative acquisitions changed: {total}")
    return total


def official_rows() -> list[dict]:
    payload = json.loads(_verified_bytes(JSON, JSON_SHA256))
    if payload.get("status", {}).get("code") != 200:
        raise ValueError("AIDE official API did not return success")
    data = payload["data"]
    items = data["items"]
    if data["paging"]["totalCount"] != 12 or len(items) != 12:
        raise ValueError("AIDE schedule page count changed")
    rows = []
    for item in items:
        grade = int(item["licenseNum"])
        if (grade not in (1, 2) or item["licenseMstSeq"] != (14 if grade == 1 else 13)
                or item["licenseName"] != f"AIDE 자격검정시험 {grade}급"
                or item["cateName"] != f"AIDE {grade}급"
                or item["gradeOpenYn"] != "Y" or item["useYn"] != "Y"):
            raise ValueError(f"AIDE exam grade or state changed: {item['licenseSeq']}")
        exam_day = item["testStartDt"][:10]
        registration_start = item["regStartDt"][:10]
        registration_end = item["regEndDt"][:10]
        result_day = item["gradeOpenStartDt"][:10]
        if (exam_day not in EXPECTED_DAYS or item["testEndDt"][:10] != exam_day
                or item["licenseYear"] != int(exam_day[:4])
                or not date.fromisoformat(registration_start)
                       <= date.fromisoformat(registration_end)
                       < date.fromisoformat(exam_day)
                       < date.fromisoformat(result_day)):
            raise ValueError(f"AIDE date mismatch: {item['licenseSeq']}")
        if item["testStartDt"][11:16] != ("14:00" if grade == 1 else "10:00"):
            raise ValueError(f"AIDE grade test time changed: {item['licenseSeq']}")
        if "시험 결과" not in item["licensePcContent"]:
            raise ValueError(f"AIDE result meaning changed: {item['licenseSeq']}")
        rows.append({
            "license_seq": item["licenseSeq"], "grade": grade,
            "round": item["licenseChasi"], "registration_start": registration_start,
            "registration_end": registration_end, "exam_date": exam_day,
            "exam_time": item["testStartDt"][11:16], "result_date": result_day,
        })
    if Counter(row["grade"] for row in rows) != {1: 6, 2: 6}:
        raise ValueError("AIDE grade counts changed")
    if {row["exam_date"] for row in rows} != set(EXPECTED_DAYS):
        raise ValueError("AIDE exam days changed")
    if len({row["license_seq"] for row in rows}) != 12:
        raise ValueError("Duplicate AIDE license sequence")
    return sorted(rows, key=lambda row: (row["exam_date"], row["grade"]))


def catalog_identity(connection: sqlite3.Connection) -> None:
    row = connection.execute(
        "SELECT id,name,grade,family,managing_body,status,registration_number "
        "FROM qualification WHERE id=?", (QID,),
    ).fetchone()
    expected = (QID, NAME, "1급,2급", "private", "사단법인 한국인공지능협회",
                "등록완료", "2021-000946")
    if row != expected:
        raise ValueError(f"AIDE PQI catalog identity changed: {row}")


def build_events(rows: list[dict]) -> list[dict]:
    events = []
    for index, row in enumerate(rows, 1):
        event = empty_event(f"{SOURCE_ID}:{row['license_seq']}", SOURCE_ID,
                            index, NAME, row)
        event.update(
            source_record_id=str(row["license_seq"]), source_record_url=SOURCE_URL,
            qualification_id=QID, qualification_type="등록민간자격",
            exam_title=f"AIDE {row['grade']}급 {row['round']}회 시험",
            exam_kind="정기시험", round_label=f"{row['round']}회",
            phase="unspecified", phase_raw=f"{row['grade']}급 시험",
            schedule_year=row["exam_date"][:4],
            schedule_year_basis="official_booking_json",
            registration_start=row["registration_start"],
            registration_end=row["registration_end"],
            online_registration_raw=f"{row['registration_start']}~{row['registration_end']}",
            online_registration_start=row["registration_start"],
            online_registration_end=row["registration_end"],
            exam_date_raw=row["exam_date"], exam_start=row["exam_date"],
            exam_end=row["exam_date"], exam_start_time=row["exam_time"],
            exam_location="온라인", result_date=row["result_date"],
        )
        events.append(event)
    return events


def import_events(connection: sqlite3.Connection, events: list[dict]) -> None:
    connection.execute("PRAGMA foreign_keys=ON")
    with connection:
        upsert_source(connection, {
            "id": SOURCE_ID, "title": "AIDE 1급·2급 공개 접수 및 시험 일정",
            "provider": "크라우드웍스(한국인공지능협회 공식 연결)",
            "source_url": SOURCE_URL,
            "raw_path": str(JSON.relative_to(ROOT)).replace("\\", "/"),
            "retrieved_at_kst": datetime.now(timezone(timedelta(hours=9))).isoformat(timespec="seconds"),
            "source_modified_at": None, "sha256": JSON_SHA256, "rows": len(events),
        })
        connection.execute("DELETE FROM exam_event WHERE source_id=?", (SOURCE_ID,))
        connection.executemany(INSERT_EVENT, events)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, default=ROOT / "catalog.sqlite3")
    parser.add_argument("--audit-output", type=Path, default=AUDIT)
    parser.add_argument("--import", dest="do_import", action="store_true")
    args = parser.parse_args()
    issuer_link()
    total = cumulative_acquisitions()
    rows = official_rows()
    with sqlite3.connect(args.database, timeout=30) as connection:
        catalog_identity(connection)
        events = build_events(rows)
        if args.do_import:
            import_events(connection, events)
    args.audit_output.write_text(json.dumps({
        "booking_page": SOURCE_URL, "booking_api": API_URL,
        "issuer_link": ISSUER_URL, "pqi_registration": PQI_URL,
        "raw_json_sha256": JSON_SHA256, "issuer_html_sha256": ISSUER_SHA256,
        "pqi_html_sha256": PQI_SHA256,
        "cumulative_acquired_2022_2025": total,
        "qualification_id": QID, "events": rows, "imported": args.do_import,
    }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"imported": args.do_import, "events": len(events), "acquired": total}))


if __name__ == "__main__":
    main()
