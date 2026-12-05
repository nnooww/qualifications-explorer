"""Archive the issuer's 2026 digital-forensics exam JSON and PQI identity."""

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
AUDIT = ROOT / "audit_forensic_2026_dec_agent.json"
QID = "P:2011-0185"
ISSUER = "사단법인 한국포렌식학회"
SCHEDULE_URL = "https://exam.forensickorea.org/web/exam/schedule.do"
API_URL = "https://exam.forensickorea.org/api/examSchedule/selectList.do"
PQI_URL = "https://www.pqi.or.kr/inf/qul/infQulBasDetail.do?qulId=2672"
EXPECTED = [
    ("260", "26", "필기", "2026-03-16", "2026-03-27", "2026-04-18", "2026-04-24", "2026-05-01"),
    ("261", "26", "실기", "2026-04-27", "2026-05-08", "2026-06-13", "2026-07-17", "2026-07-24"),
    ("262", "27", "필기", "2026-08-10", "2026-08-21", "2026-09-12", "2026-09-18", "2026-09-25"),
    ("263", "27", "실기", "2026-09-21", "2026-10-08", "2026-11-21", "2026-12-11", "2026-12-18"),
]


def fetch(url: str, filename: str, *, params: dict | None = None) -> tuple[dict, bytes]:
    response = requests.get(
        url, params=params, timeout=30,
        headers={"User-Agent": "Mozilla/5.0", "Referer": SCHEDULE_URL},
    )
    response.raise_for_status()
    body = response.content
    path = RAW / filename
    path.write_bytes(body)
    return {
        "url": response.url,
        "raw_path": path.relative_to(ROOT).as_posix(),
        "sha256": hashlib.sha256(body).hexdigest(),
        "bytes": len(body),
        "http_status": response.status_code,
    }, body


def schedule_rows(body: bytes) -> list[dict]:
    payload = json.loads(body)
    if payload.get("ok") is not True:
        raise ValueError("Official forensics schedule API did not succeed")
    rows = payload.get("items")
    if not isinstance(rows, list) or len(rows) != 4:
        raise ValueError("Expected four published 2026 exam stages")
    actual = [
        (str(row["examId"]), str(row["examSession"]), row["examType"],
         row["examStartDate"], row["examEndDate"], row["examDate"],
         row["examAnnounceDate"], row["examFinalDate"])
        for row in rows
    ]
    if actual != EXPECTED:
        raise ValueError(f"Official 2026 stages changed: {actual}")
    if any(row["examNmCd"] != "2" or row["examNm"] != "디지털포렌식 전문가 2급"
           for row in rows):
        raise ValueError("Issuer API exam identity changed")
    return rows


def pqi_proof(body: bytes) -> dict:
    soup = BeautifulSoup(body.decode("utf-8", errors="replace"), "html.parser")
    if row_value(soup, "등록번호") != QID[2:] or ISSUER not in row_value(soup, "자격발급기관"):
        raise ValueError("PQI registration or issuer mismatch")
    if "디지털포렌식전문가" not in soup.get_text(" ", strip=True):
        raise ValueError("PQI qualification name mismatch")
    rows = []
    for tr in soup.select("#grdStatTb tbody tr"):
        cells = [td.get_text(" ", strip=True) for td in tr.find_all("td", recursive=False)]
        if len(cells) == 7 and cells[0].isdigit():
            rows.append((int(cells[0]), cells[1], int(cells[5].replace(",", ""))))
    if not rows:
        raise ValueError("PQI acquisition table missing")
    highest = max(rows, key=lambda row: row[2])
    if highest != (2015, "2급(공인)", 408):
        raise ValueError(f"Unexpected single grade/year acquisition maximum: {highest}")
    return {
        "single_grade_annual_max": {
            "year": highest[0], "grade": highest[1], "acquisitions": highest[2],
        },
        "lifetime_unique_over_1000_proven": False,
        "note": "A maximum annual single-grade acquisition count of 408 neither proves nor disproves more than 1,000 distinct lifetime acquirers.",
    }


def main() -> None:
    RAW.mkdir(exist_ok=True)
    with sqlite3.connect(f"file:{ROOT / 'catalog.sqlite3'}?mode=ro", uri=True) as connection:
        row = connection.execute(
            "SELECT name,managing_body,status,registration_number,accredited,grade_accredited "
            "FROM qualification WHERE id=?", (QID,),
        ).fetchone()
        if row != ("디지털포렌식전문가", ISSUER, "등록완료", QID[2:],
                   "부분공인", "1급(N),2급(Y)"):
            raise ValueError(f"Catalog identity changed: {row}")
        if connection.execute(
            "SELECT count(*) FROM exam_event WHERE qualification_id=?", (QID,),
        ).fetchone()[0]:
            raise ValueError("Digital-forensics exam stages already saved")
    page, page_body = fetch(SCHEDULE_URL, "forensic_2026_schedule_page_20261206_agent.html")
    if "2026연간일정" not in page_body.decode("utf-8", errors="replace"):
        raise ValueError("Issuer schedule page no longer identifies 2026")
    api, api_body = fetch(
        API_URL, "forensic_2026_schedule_api_20261206_agent.json",
        params={"maxYear": "true", "order": "EXAM_SESSION"},
    )
    rows = schedule_rows(api_body)
    pqi, pqi_body = fetch(PQI_URL, "forensic_pqi_2011_0185_20261206_agent.html")
    proof = pqi_proof(pqi_body)
    audit = {
        "checked_at_kst": dt.datetime.now(dt.timezone(dt.timedelta(hours=9))).isoformat(timespec="seconds"),
        "qualification_id": QID,
        "issuer": ISSUER,
        "issuer_schedule_page": page,
        "issuer_schedule_api": api,
        "pqi_source": pqi,
        "pqi_acquisition_evidence": proof,
        "official_stages": [
            {key: row[key] for key in (
                "examId", "examNm", "examSession", "examType", "examStartDate",
                "examEndDate", "examDate", "examAnnounceDate", "examFinalDate",
                "examStartTime", "examEndTime",
            )}
            for row in rows
        ],
        "future_exam_dates": 0,
        "pending_2026_result": {"examId": "263", "result_date": "2026-12-11"},
        "date_mapping": {
            "result_date": "examAnnounceDate (공식 표의 발표)",
            "result_date_end": "examFinalDate (공식 표의 최종)",
            "note": "These are two distinct milestones, not a continuous announcement period.",
        },
        "shared_db_modified": False,
    }
    AUDIT.write_text(json.dumps(audit, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"audit": str(AUDIT), "official_stages": len(rows),
                      "pending_result": "2026-12-11"}, ensure_ascii=True))


if __name__ == "__main__":
    main()
