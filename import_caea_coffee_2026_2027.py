"""Import official 1st/2nd grade coffee-barista exam days with source checks."""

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
KST = timezone(timedelta(hours=9))
AS_OF = date(2026, 11, 25)
QUALIFICATION_ID = "P:2008-0125"
ISSUER = "(사)한국능력교육개발원"
SOURCES = {
    (1, "annual"): {
        "path": "raw/private_next_coffee_grade1_annual_20261125.html",
        "sha256": "74dc8511b556a3fc0b94b87d8da3b9285c431a500a8e1f85e5b9534a9db6aad6",
        "url": "https://www.caea.or.kr/pc/i_html/sub3_menu_3.php?part_idx=42",
        "id": "caea-coffee-grade1-annual-2027",
    },
    (2, "annual"): {
        "path": "raw/private_next_coffee_grade2_annual_20261125.html",
        "sha256": "e6e4cdfff5af071190b68c28bc8a86061694910d6b7cef4d6bab209113acd444",
        "url": "https://www.caea.or.kr/pc/i_html/sub3_menu_3.php?part_idx=52",
        "id": "caea-coffee-grade2-annual-2027",
    },
    (1, "practical"): {
        "path": "raw/private_next_coffee_grade1_practical_20261125.html",
        "sha256": "b8ccf21edcba67a33e6f66b34b1ce028faf03bf249722a26c102eabc4fee5a25",
        "url": "https://www.ekcba.or.kr/pc/html/sub2_menu_1_2.php",
        "id": "caea-coffee-grade1-sites-2026",
    },
    (2, "practical"): {
        "path": "raw/private_next_coffee_grade2_practical_20261125.html",
        "sha256": "a57e0a5be49214d36acc4005f33047c3bbf0b818481cbab2a2b80c220465ec8b",
        "url": "https://www.ekcba.or.kr/pc/html/sub2_menu_1_1.php",
        "id": "caea-coffee-grade2-sites-2026",
    },
}
IDENTITY_FILES = (
    ("raw/private_next_caea_home_20261125.html", "c6aa82e83d56f06d1392d213e086917fe7dbec458b49b840ca10a0f8862791ce"),
    ("raw/private_next_coffee_pqi_20261125.html", "17a2d7fbb9d6013f42a0221242ee041e3167ceb16f54c088ce0df9048a935388"),
)
WEEKDAY = {"월": 0, "화": 1, "수": 2, "목": 3, "금": 4, "토": 5, "일": 6}
DATED = re.compile(r"(\d{4}-\d{2}-\d{2})\s*\(\s*([월화수목금토일])\s*\)")
MMDD = re.compile(r"(\d{1,2})월\s*(\d{1,2})일")


def verified_page(spec: dict) -> BeautifulSoup:
    content = (ROOT / spec["path"]).read_bytes()
    if hashlib.sha256(content).hexdigest() != spec["sha256"]:
        raise ValueError(f"Official coffee page changed: {spec['path']}")
    return BeautifulSoup(content, "html.parser", from_encoding="euc-kr")


def verify_identity(connection: sqlite3.Connection) -> dict:
    for path, digest in IDENTITY_FILES:
        if hashlib.sha256((ROOT / path).read_bytes()).hexdigest() != digest:
            raise ValueError(f"Identity source changed: {path}")
    home = (ROOT / IDENTITY_FILES[0][0]).read_text(encoding="utf-8")
    if "ekcba.or.kr/pc/" not in home:
        raise ValueError("Issuing body homepage no longer points to coffee exam site")
    sister_site = (ROOT / SOURCES[(2, "practical")]["path"]).read_text(encoding="euc-kr")
    if "caea.or.kr/pc/" not in sister_site:
        raise ValueError("Coffee association no longer points to annual-plan site")
    pqi = BeautifulSoup((ROOT / IDENTITY_FILES[1][0]).read_bytes(), "html.parser")
    text = pqi.get_text(" ", strip=True)
    if not all(part in text for part in ("2008-0125", "커피바리스타", ISSUER)):
        raise ValueError("Official PQI registration identity missing")
    connection.row_factory = sqlite3.Row
    found = connection.execute(
        "SELECT id,name,family,managing_body,status,registration_number FROM qualification WHERE id=?",
        (QUALIFICATION_ID,),
    ).fetchone()
    item = dict(found) if found else None
    expected = {
        "id": QUALIFICATION_ID, "name": "커피바리스타",
        "family": "private", "managing_body": ISSUER,
        "status": "등록완료", "registration_number": "2008-0125",
    }
    if item != expected:
        raise ValueError(f"Current PQI record changed: {item}")
    return item


def cells(page: BeautifulSoup):
    for tr in page.find_all("tr"):
        values = [cell.get_text(" ", strip=True)
                  for cell in tr.find_all(["th", "td"], recursive=False)]
        if len(values) == 5:
            yield values


def valid_day_label(raw: str) -> tuple[str, bool]:
    match = DATED.search(raw)
    if not match:
        raise ValueError(f"Expected full official date: {raw}")
    value = date.fromisoformat(match.group(1))
    return value.isoformat(), value.weekday() == WEEKDAY[match.group(2)]


def make_event(spec: dict, grade: int, phase: str, record: str,
               exam_day: str, payload: dict, *, reg_start: str | None = None,
               reg_end: str | None = None, result: str | None = None,
               location: str | None = None, round_label: str | None = None) -> dict:
    identifier = f"{spec['id']}:{record}"
    event = empty_event(identifier, spec["id"], payload["source_row"],
                        "커피바리스타", payload)
    kind = "필기검정" if phase == "written" else "실기검정"
    title = f"커피바리스타 {grade}급 {kind}"
    if location:
        title += f" ({location})"
    event.update(
        source_record_id=record,
        source_record_url=spec["url"],
        qualification_id=QUALIFICATION_ID,
        qualification_type="등록민간자격",
        exam_title=title,
        exam_kind="정기검정" if phase == "written" else "지역별 수시검정",
        round_label=round_label,
        phase=phase,
        phase_raw=kind,
        schedule_year=exam_day[:4],
        schedule_year_basis=("official_full_date" if payload["year_explicit"]
                             else "same_2026_annual_schedule_and_current_2026_site_list"),
        registration_start=reg_start,
        registration_end=reg_end,
        online_registration_start=reg_start if phase == "written" else None,
        online_registration_end=reg_end if phase == "written" else None,
        online_registration_raw=payload.get("registration_raw") if phase == "written" else None,
        exam_date_raw=payload["exam_raw"],
        exam_start=exam_day,
        exam_end=exam_day,
        exam_start_time="10:00" if phase == "written" else None,
        exam_location=location,
        result_date=result,
    )
    return event


def parse_annual(spec: dict, grade: int) -> tuple[list[dict], list[dict]]:
    page = verified_page(spec)
    text = page.get_text(" ", strip=True)
    if f"커피바리스타 {grade}급" not in text or "수시" not in text:
        raise ValueError("Annual grade/method heading missing")
    events, warnings = [], []
    rows = [row for row in cells(page)
            if re.fullmatch(r"\d+\s*회", row[0]) and row[1] == f"커피바리스타 {grade}급"]
    if len(rows) != 26:
        raise ValueError(f"Expected 26 annual rows for grade {grade}, got {len(rows)}")
    for line, row in enumerate(rows, 1):
        round_number = int(re.search(r"\d+", row[0]).group())
        dates = DATED.findall(row[2])
        if len(dates) != 2:
            raise ValueError(f"Registration dates missing in annual round {round_number}")
        reg_start_date, start_weekday = dates[0]
        reg_end_date, end_weekday = dates[1]
        exam_day, exam_weekday_valid = valid_day_label(row[3])
        result_day, result_weekday_valid = valid_day_label(row[4])
        if not exam_weekday_valid or not result_weekday_valid or result_day < exam_day:
            warnings.append({"grade": grade, "round": round_number, "issue": "exam_or_result_weekday_mismatch", "raw": row})
            continue
        if date.fromisoformat(exam_day) < AS_OF:
            continue
        registration_ok = (
            date.fromisoformat(reg_start_date).weekday() == WEEKDAY[start_weekday]
            and date.fromisoformat(reg_end_date).weekday() == WEEKDAY[end_weekday]
            and reg_start_date <= reg_end_date < exam_day
        )
        if not registration_ok:
            warnings.append({"grade": grade, "round": round_number,
                             "issue": "registration_weekday_or_order_mismatch", "raw": row})
        payload = {"source_row": line, "official_row": row,
                   "year_explicit": True, "exam_raw": row[3],
                   "registration_raw": row[2] if registration_ok else None}
        events.append(make_event(
            spec, grade, "written", f"{grade}:{round_number}", exam_day, payload,
            reg_start=reg_start_date if registration_ok else None,
            reg_end=reg_end_date if registration_ok else None,
            result=result_day,
            round_label=f"제{round_number}회",
        ))
    return events, warnings


def mmdd(raw: str, year: int) -> str:
    match = MMDD.search(raw)
    if not match:
        raise ValueError(f"Month/day missing: {raw}")
    return date(year, int(match.group(1)), int(match.group(2))).isoformat()


def parse_local_site(spec: dict, grade: int) -> tuple[list[dict], list[dict]]:
    page = verified_page(spec)
    text = page.get_text(" ", strip=True)
    if f"{grade}급 커피바리스타 일정" not in text:
        raise ValueError("Current local grade heading missing")
    events, warnings = [], []
    rows = [row for row in cells(page) if row[0].isdigit()]
    if not any(row[1] == "인터넷검정" for row in rows):
        raise ValueError("No dated written tests to anchor current-year local site calendar")
    if not any("12월 12일" in row[3] for row in rows if row[1] == "인터넷검정"):
        raise ValueError("Current-year site list does not match explicit annual plan")
    if not any("12월 26일" in row[3] for row in rows if row[1] == "인터넷검정"):
        raise ValueError("Second annual cross-check failed")
    for line, row in enumerate(rows, 1):
        exam_day = mmdd(row[3] if row[1] == "인터넷검정" else row[2], 2026)
        if date.fromisoformat(exam_day) <= AS_OF:
            continue
        result_day = mmdd(row[4] if row[1] == "인터넷검정" else row[3],
                          2027 if row[1] != "인터넷검정" and "01월" in row[3] else 2026)
        if result_day < exam_day:
            warnings.append({"grade": grade, "issue": "local_result_before_exam", "raw": row})
            continue
        if row[1] == "인터넷검정":
            # The annual plan has the remaining December dates with explicit years.
            if exam_day != "2026-11-28":
                continue
            payload = {"source_row": line, "official_row": row,
                       "year_explicit": False, "exam_raw": row[3],
                       "registration_raw": None}
            events.append(make_event(
                spec, grade, "written", f"{grade}:2026-11-28", exam_day, payload,
                result=result_day,
            ))
        else:
            site = row[4]
            location = f"{row[1]} {site}"
            payload = {"source_row": line, "official_row": row,
                       "year_explicit": False, "exam_raw": row[2],
                       "registration_raw": None}
            events.append(make_event(
                spec, grade, "practical", f"{grade}:{row[0]}:{exam_day}",
                exam_day, payload, result=result_day, location=location,
            ))
    return events, warnings


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, default=ROOT / "catalog.sqlite3")
    parser.add_argument("--import", dest="do_import", action="store_true")
    args = parser.parse_args()
    with sqlite3.connect(args.database, timeout=30) as connection:
        identity = verify_identity(connection)
        grouped, warnings = {}, []
        for (grade, kind), spec in SOURCES.items():
            events, issues = (parse_annual(spec, grade) if kind == "annual"
                              else parse_local_site(spec, grade))
            grouped[(grade, kind)] = events
            warnings.extend(issues)
        events = [event for group in grouped.values() for event in group]
        identities = [event["id"] for event in events]
        if len(identities) != len(set(identities)):
            raise ValueError("Duplicate deterministic coffee event IDs")
        if args.do_import:
            connection.execute("PRAGMA foreign_keys=ON")
            with connection:
                for (grade, kind), spec in SOURCES.items():
                    source_events = grouped[(grade, kind)]
                    upsert_source(connection, {
                        "id": spec["id"],
                        "title": f"한국커피바리스타협회 커피바리스타 {grade}급 "
                                 f"{'연간 필기계획' if kind == 'annual' else '지역별 실기일정'}",
                        "provider": "(사)한국커피바리스타협회",
                        "source_url": spec["url"],
                        "raw_path": spec["path"],
                        "retrieved_at_kst": datetime.now(KST).isoformat(timespec="seconds"),
                        "source_modified_at": None,
                        "sha256": spec["sha256"],
                        "rows": len(source_events),
                    })
                    connection.execute("DELETE FROM exam_event WHERE source_id=?", (spec["id"],))
                    connection.executemany(INSERT_EVENT, source_events)
            count = connection.execute(
                "SELECT COUNT(*) FROM exam_event WHERE source_id IN (?,?,?,?)",
                tuple(spec["id"] for spec in SOURCES.values()),
            ).fetchone()[0]
            if count != len(events):
                raise ValueError(f"Expected {len(events)} coffee events, found {count}")
    audit = {
        "checked_at_kst": datetime.now(KST).isoformat(timespec="seconds"),
        "identity": identity,
        "pqi_url": "https://www.pqi.or.kr/inf/qul/infQulBasDetail.do?qulId=229",
        "identity_sources": [{"path": path, "sha256": digest} for path, digest in IDENTITY_FILES],
        "sources": [{"grade": grade, "kind": kind, **spec,
                     "events": len(grouped[(grade, kind)])}
                    for (grade, kind), spec in SOURCES.items()],
        "events": len(events),
        "warnings": warnings,
        "limits": [
            "PQI registration has one number for grades 1 and 2; event titles preserve each grade.",
            "Annual written plan provides explicit years. The local practical lists omit years; 2026 is anchored to matching December tests in the explicit annual plan and the November 2026 collection date.",
            "Annual rows with weekday errors in registration windows retain exam dates only; no registration dates are invented.",
            "Practical sessions are site-specific and may be changed or closed by the issuer.",
        ],
        "imported": args.do_import,
    }
    target = ROOT / "audit_caea_coffee_2026_2027.json"
    target.write_text(json.dumps(audit, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"imported": args.do_import, "events": len(events),
                      "by_source": {spec["id"]: len(grouped[(grade, kind)])
                                    for (grade, kind), spec in SOURCES.items()},
                      "warnings": len(warnings)}, ensure_ascii=False))


if __name__ == "__main__":
    main()
