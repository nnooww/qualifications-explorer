"""Freeze the issuer's December 2026 hospital-service coordinator exam notice."""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import pathlib
import re
import sqlite3

import bs4
import requests

from audit_private_fourth10_20261205_agent import row_value


ROOT = pathlib.Path(__file__).resolve().parent
RAW = ROOT / "raw"
AUDIT_PATH = ROOT / "audit_koas_hospital_202612_agent.json"
QID = "P:2008-0047"
NAME = "병원서비스코디네이터"
ISSUER = "(사)한국서비스진흥협회"
REG = "2008-0047"
HOME_URL = "https://www.koas.or.kr/"
CALENDAR_URL = "https://www.koas.or.kr/html/exam/exam2_1.asp"
PROFILE_URL = "https://www.koas.or.kr/html/exam/exam1_1.asp"
PQI_URL = "https://www.pqi.or.kr/inf/qul/infQulBasDetail.do?qulId=93"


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


def parse_calendar(html: str) -> dict:
    soup = bs4.BeautifulSoup(html, "html.parser")
    tables = [table for table in soup.find_all("table")
              if all(word in table.get_text(" ", strip=True)
                     for word in ("차수", "원서접수", "시험시행", "결과발표", "12차"))]
    assert len(tables) == 1, len(tables)
    rows = []
    for tr in tables[0].find_all("tr"):
        cells = [td.get_text(" ", strip=True) for td in tr.find_all("td", recursive=False)]
        if len(cells) == 4 and cells[0] == "12차":
            rows.append(cells)
    assert len(rows) == 1, rows
    cells = rows[0]
    dates = re.findall(r"20\d{2}-\d{2}-\d{2}", " ".join(cells[1:]))
    assert dates == ["2026-12-01", "2026-12-21", "2026-12-25", "2026-12-31"], dates
    page = soup.get_text(" ", strip=True)
    assert "온라인 : 매월 25일~27일 사이 응시자 자율 응시" in page
    assert "오프라인 : 개별 공지" in page
    assert dt.date.fromisoformat(dates[2]).weekday() == 4
    return {
        "calendar_round": 12, "registration_start": dates[0],
        "registration_end": dates[1], "nominal_exam_date": dates[2],
        "online_exam_start": dates[2], "online_exam_end": "2026-12-27",
        "result_date": dates[3], "official_row": cells,
        "online_window_notice": "온라인 : 매월 25일~27일 사이 응시자 자율 응시",
        "offline_notice": "오프라인 : 개별 공지",
    }


def main() -> None:
    RAW.mkdir(exist_ok=True)
    with sqlite3.connect(f"file:{ROOT / 'catalog.sqlite3'}?mode=ro", uri=True) as db:
        q = db.execute(
            "SELECT name,managing_body,status,registration_number,grade "
            "FROM qualification WHERE id=?", (QID,),
        ).fetchone()
        assert q == (NAME, ISSUER, "등록완료", REG, "등급없음"), q
        prior = db.execute(
            "SELECT count(*) FROM exam_event WHERE qualification_id=? "
            "AND (exam_start>='2026-12-06' OR result_date>='2026-12-06')",
            (QID,),
        ).fetchone()[0]
        assert prior == 0, prior
    home, home_html = save(HOME_URL, "koas_hospital_home_20261206_agent.html")
    home_text = bs4.BeautifulSoup(home_html, "html.parser").get_text(" ", strip=True)
    banner = home_text[home_text.index("자격시험 시행공고"):]
    assert "2026.12.01 ~ 2026.12.21" in banner
    assert "2026.12.25(금)" in banner
    assert "(144회) 병원서비스코디네이터" in banner
    calendar, calendar_html = save(CALENDAR_URL, "koas_hospital_calendar_20261206_agent.html")
    schedule = parse_calendar(calendar_html)
    profile, profile_html = save(PROFILE_URL, "koas_hospital_profile_20261206_agent.html")
    profile_text = bs4.BeautifulSoup(profile_html, "html.parser").get_text(" ", strip=True)
    assert NAME in profile_text and "제2008-0047호" in profile_text
    assert "4지 선다형 객관식 필기시험" in profile_text
    pqi, pqi_html = save(PQI_URL, "koas_pqi_2008_0047_20261206_agent.html")
    soup = bs4.BeautifulSoup(pqi_html, "html.parser")
    assert row_value(soup, "등록번호") == REG
    assert ISSUER in row_value(soup, "자격발급기관")
    proof = {"year": 2010, "grade": "등급없음", "acquirers": 6601}
    assert any(
        (lambda c: len(c) == 7 and c[0] == "2010" and c[1] == "등급없음"
         and int(c[5].replace(",", "")) == 6601)(
             [td.get_text(" ", strip=True) for td in tr.find_all("td", recursive=False)])
        for tr in soup.select("#grdStatTb tbody tr")
    )
    audit = {
        "checked_at_kst": dt.datetime.now(dt.timezone(dt.timedelta(hours=9))).isoformat(timespec="seconds"),
        "qualification_id": QID, "name": NAME, "issuer": ISSUER,
        "registration_number": REG, "issuer_round": 144,
        "pqi_prior_single_grade_annual_over_1000": proof,
        "home_source": home, "calendar_source": calendar,
        "profile_source": profile, "pqi_source": pqi,
        "event": schedule,
        "interpretation": "The calendar's 2026-12-25 is the nominal test date. Its separate online instruction permits self-scheduled examination from 2026-12-25 through 2026-12-27. Offline sessions are separately notified; no offline date is inferred.",
        "shared_db_modified": False,
    }
    AUDIT_PATH.write_text(json.dumps(audit, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"qualification_id": QID, "exam_start": schedule["online_exam_start"],
                      "exam_end": schedule["online_exam_end"], "result_date": schedule["result_date"],
                      "prior_acquirers": proof["acquirers"]}, ensure_ascii=True))


if __name__ == "__main__":
    main()
