"""Pin the hacking-security issuer's fourth 2026 grade-2 round."""

from __future__ import annotations

import datetime as dt
import hashlib
import json
from pathlib import Path
import sqlite3

from bs4 import BeautifulSoup
import requests

from audit_private_fourth10_20261205_agent import row_value


ROOT = Path(__file__).resolve().parent
RAW = ROOT / "raw"
AUDIT = ROOT / "audit_nahs_hacking_2026_dec_agent.json"
QID = "P:2008-0107"
ISSUER = "사단법인 한국해킹보안협회"
SCHEDULE_URL = "https://nahs.or.kr/license/license_schedule.php"
PROFILE_URL = "https://nahs.or.kr/license/index.php"
PQI_URL = "https://www.pqi.or.kr/inf/qul/infQulBasDetail.do?qulId=193"


def fetch(url: str, filename: str, encoding: str) -> tuple[dict, str]:
    response = requests.get(url, timeout=30, headers={"User-Agent": "Mozilla/5.0"})
    response.raise_for_status()
    body = response.content
    path = RAW / filename
    path.write_bytes(body)
    source = {
        "url": response.url, "raw_path": path.relative_to(ROOT).as_posix(),
        "sha256": hashlib.sha256(body).hexdigest(), "bytes": len(body),
        "http_status": response.status_code, "encoding": encoding,
    }
    return source, body.decode(encoding, errors="replace")


def schedule_round(html: str) -> dict:
    soup = BeautifulSoup(html, "html.parser")
    text = soup.get_text(" ", strip=True)
    if "2026년 검정기준 및 연간일정" not in text:
        raise ValueError("Issuer schedule year changed")
    candidates = []
    for table in soup.find_all("table"):
        rows = [
            [cell.get_text(" ", strip=True)
             for cell in tr.find_all(["th", "td"], recursive=False)]
            for tr in table.find_all("tr")
        ]
        if (len(rows) == 5 and rows[0] == ["구분", "1회", "2회", "3회", "4회"]
                and "해킹보안전문가 2급" in " ".join(rows[1])):
            candidates.append(rows)
    if len(candidates) != 1:
        raise ValueError("Could not uniquely identify grade-2 issuer table")
    rows = candidates[0]
    if not ("필기시험과 실기시험" in " ".join(rows[1])
            and rows[2][0] == "실기/필기 접수일자"
            and rows[3][0] == "실기/필기 시험일자"
            and rows[4][0] == "합격자 발표"):
        raise ValueError("Issuer phase labels changed")
    fourth = (rows[2][4], rows[3][4], rows[4][4])
    if fourth != ("12.02(수) ~ 12.09(수)", "12.12(토)", "12.18(금)"):
        raise ValueError(f"Fourth-round dates changed: {fourth}")
    if "온라인 상설검정 시행" not in text or "해킹보안전문가 주니어" not in text:
        raise ValueError("Separate ongoing grades not identified")
    return {
        "round": 4, "grade": "2급", "phases": ["필기", "실기"],
        "registration_start": "2026-12-02",
        "registration_end": "2026-12-09",
        "exam_date": "2026-12-12",
        "result_date": "2026-12-18",
        "official_cells": list(fourth),
        "ongoing_grades_excluded": ["3급", "주니어"],
    }


def pqi_evidence(html: str) -> dict:
    soup = BeautifulSoup(html, "html.parser")
    if row_value(soup, "등록번호") != QID[2:]:
        raise ValueError("PQI registration mismatch")
    if ISSUER not in row_value(soup, "자격발급기관"):
        raise ValueError("PQI issuer mismatch")
    if "해킹보안전문가" not in row_value(soup, "자격명"):
        raise ValueError("PQI qualification name mismatch")
    rows = []
    for tr in soup.select("#grdStatTb tbody tr"):
        cells = [td.get_text(" ", strip=True) for td in tr.find_all("td", recursive=False)]
        if len(cells) == 7 and cells[0].isdigit():
            rows.append((int(cells[0]), cells[1], int(cells[5].replace(",", ""))))
    highest = max(rows, key=lambda item: item[2], default=None)
    if highest != (2017, "3급", 232):
        raise ValueError(f"Unexpected PQI annual maximum: {highest}")
    return {
        "prior_single_grade_annual_max": {
            "year": highest[0], "grade": highest[1], "acquisitions": highest[2],
        },
        "lifetime_unique_over_1000_proven": False,
        "note": "The official annual single-grade maximum of 232 does not establish the number of distinct lifetime acquirers.",
    }


def main() -> None:
    RAW.mkdir(exist_ok=True)
    with sqlite3.connect(f"file:{ROOT / 'catalog.sqlite3'}?mode=ro", uri=True) as connection:
        row = connection.execute(
            "SELECT name,managing_body,status,registration_number,accredited,grade_accredited "
            "FROM qualification WHERE id=?", (QID,),
        ).fetchone()
        if row != ("해킹보안전문가", ISSUER, "등록완료", QID[2:], "등록", "N"):
            raise ValueError(f"Catalog identity mismatch: {row}")
        if connection.execute(
            "SELECT count(*) FROM exam_event WHERE qualification_id=?", (QID,),
        ).fetchone()[0]:
            raise ValueError("Qualification already has exam events")
    schedule, schedule_html = fetch(
        SCHEDULE_URL, "nahs_hacking_2026_schedule_20261206_agent.html", "euc-kr",
    )
    round4 = schedule_round(schedule_html)
    profile, profile_html = fetch(
        PROFILE_URL, "nahs_hacking_profile_20261206_agent.html", "euc-kr",
    )
    profile_text = BeautifulSoup(profile_html, "html.parser").get_text(" ", strip=True)
    if not all(fragment in profile_text for fragment in
               ("해킹보안전문가 2급", "2008-0107", "(사)한국해킹보안협회")):
        raise ValueError("Issuer profile does not match registration and grade")
    pqi, pqi_html = fetch(PQI_URL, "nahs_hacking_pqi_20261206_agent.html", "utf-8")
    proof = pqi_evidence(pqi_html)
    audit = {
        "checked_at_kst": dt.datetime.now(dt.timezone(dt.timedelta(hours=9))).isoformat(timespec="seconds"),
        "qualification_id": QID, "issuer": ISSUER, "registration_number": QID[2:],
        "accreditation": "등록 민간자격 (2급 포함)",
        "issuer_schedule": schedule, "issuer_profile": profile, "pqi_source": pqi,
        "pqi_acquisition_evidence": proof,
        "fourth_round": round4,
        "future_events_to_add": 1,
        "method_limit": "Issuer annual table gives one combined exam date for the written and practical components; do not invent separate stage times. Grades 3 and junior are on-demand online exams and do not inherit the grade-2 date.",
        "shared_db_modified": False,
    }
    AUDIT.write_text(json.dumps(audit, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"audit": str(AUDIT), "exam_date": round4["exam_date"],
                      "result_date": round4["result_date"]}, ensure_ascii=True))


if __name__ == "__main__":
    main()
