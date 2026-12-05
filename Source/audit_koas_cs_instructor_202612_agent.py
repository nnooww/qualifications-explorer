"""Freeze the official KOAS December 2026 CS-instructor exam evidence."""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import pathlib
import sqlite3

import bs4
import requests

from audit_koas_hospital_202612_agent import (
    CALENDAR_URL, HOME_URL, ISSUER, ROOT, parse_calendar,
)
from audit_private_fourth10_20261205_agent import row_value


RAW = ROOT / "raw"
AUDIT_PATH = ROOT / "audit_koas_cs_instructor_202612_agent.json"
QID = "P:2013-0381"
NAME = "CS강사"
REG = "2013-0381"
PQI_URL = "https://www.pqi.or.kr/inf/qul/infQulBasDetail.do?qulId=7646"
PROFILES = {
    "1급": "https://www.koas.or.kr/html/exam/exam1_4.asp",
    "2급": "https://www.koas.or.kr/html/exam/exam1_3.asp",
}


def save(url: str, filename: str) -> tuple[dict, str]:
    response = requests.get(url, timeout=30, headers={"User-Agent": "Mozilla/5.0"})
    response.raise_for_status()
    body = response.content
    path = RAW / filename
    path.write_bytes(body)
    return {
        "url": url, "raw_path": path.relative_to(ROOT).as_posix(),
        "sha256": hashlib.sha256(body).hexdigest(), "bytes": len(body),
        "http_status": response.status_code, "encoding": "utf-8",
    }, body.decode("utf-8", errors="replace")


def main() -> None:
    with sqlite3.connect(f"file:{ROOT / 'catalog.sqlite3'}?mode=ro", uri=True) as db:
        q = db.execute(
            "SELECT name,managing_body,status,registration_number,grade "
            "FROM qualification WHERE id=?", (QID,),
        ).fetchone()
        assert q == (NAME, ISSUER, "등록완료", REG, "1급,2급"), q
        future = db.execute(
            "SELECT count(*) FROM exam_event WHERE qualification_id=? "
            "AND (exam_start>='2026-12-06' OR result_date>='2026-12-06')", (QID,),
        ).fetchone()[0]
        assert future == 0, future
    home, home_html = save(HOME_URL, "koas_cs_instructor_home_20261206_agent.html")
    text = bs4.BeautifulSoup(home_html, "html.parser").get_text(" ", strip=True)
    banner = text[text.index("자격시험 시행공고"):]
    assert "2026.12.01 ~ 2026.12.21" in banner
    assert "2026.12.25(금)" in banner
    assert "(104회) CS강사 1급" in banner
    assert "(104회) CS강사 2급" in banner
    calendar, calendar_html = save(CALENDAR_URL, "koas_cs_instructor_calendar_20261206_agent.html")
    schedule = parse_calendar(calendar_html)
    calendar_text = bs4.BeautifulSoup(calendar_html, "html.parser").get_text(" ", strip=True)
    assert "CS강사2급" in calendar_text and "CS강사1급" in calendar_text
    profiles = {}
    for grade, url in PROFILES.items():
        source, html = save(url, f"koas_cs_instructor_profile_{grade[0]}_20261206_agent.html")
        t = bs4.BeautifulSoup(html, "html.parser").get_text(" ", strip=True)
        assert f"CS강사 {grade}" in t and "제2013-0381호" in t
        assert "객관식 필기시험" in t
        profiles[grade] = source
    pqi_path = RAW / "koas_pqi_2013_0381_20261206_agent.html"
    pqi_body = pqi_path.read_bytes()
    pqi = {
        "url": PQI_URL, "raw_path": pqi_path.relative_to(ROOT).as_posix(),
        "sha256": hashlib.sha256(pqi_body).hexdigest(), "bytes": len(pqi_body),
        "http_status": 200, "encoding": "utf-8",
    }
    soup = bs4.BeautifulSoup(pqi_body, "html.parser")
    assert row_value(soup, "등록번호") == REG
    assert ISSUER in row_value(soup, "자격발급기관")
    proof = {"year": 2016, "grade": "2급", "acquirers": 1716}
    assert any(
        (lambda c: len(c) == 7 and c[0] == "2016" and c[1] == "2급"
         and int(c[5].replace(",", "")) == 1716)(
             [td.get_text(" ", strip=True) for td in tr.find_all("td", recursive=False)])
        for tr in soup.select("#grdStatTb tbody tr")
    )
    audit = {
        "checked_at_kst": dt.datetime.now(dt.timezone(dt.timedelta(hours=9))).isoformat(timespec="seconds"),
        "qualification_id": QID, "name": NAME, "issuer": ISSUER,
        "registration_number": REG, "issuer_round": 104,
        "pqi_prior_single_grade_annual_over_1000": proof,
        "home_source": home, "calendar_source": calendar,
        "profile_sources": profiles, "pqi_source": pqi,
        "event": schedule, "grades": ["1급", "2급"],
        "interpretation": "Both CS-instructor grades are explicitly named in the 104th-round issuer homepage banner. The issuer's common calendar lists both grades and shows a nominal 2026-12-25 test date, with online self-scheduled assessment through 2026-12-27 and results on 2026-12-31. Offline sittings are notified individually and are not inferred.",
        "shared_db_modified": False,
    }
    AUDIT_PATH.write_text(json.dumps(audit, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"qualification_id": QID, "grade_events": 2,
                      "exam_start": schedule["online_exam_start"],
                      "exam_end": schedule["online_exam_end"],
                      "result_date": schedule["result_date"]}, ensure_ascii=True))


if __name__ == "__main__":
    main()
