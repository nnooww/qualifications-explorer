"""Freeze the ICBA issuer calendar and reject stale notice dates as future exams."""

from __future__ import annotations

import hashlib
import json
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import requests
from bs4 import BeautifulSoup


ROOT = Path(__file__).resolve().parent
RAW = ROOT / "raw"
BASE = "http://www.icba.co.kr/default/"
SOURCES = {
    "pqi": "https://www.pqi.or.kr/inf/qul/infQulBasDetail.do?qulId=86433",
    "issuer_home": BASE + "index.php",
    "notice_january": BASE + "mp5/mp5_sub1.php?sub=01&com_board_basic=read_form&com_board_idx=12&com_board_id=1",
    "notice_december": BASE + "mp5/mp5_sub1.php?sub=01&com_board_basic=read_form&com_board_idx=11&com_board_id=1",
    **{
        f"calendar_{year}_{month:02d}": BASE
        + f"mp3/mp3_sub2.php?com_schedule_year={year}&com_schedule_month={month}&sub=02"
        for year, month in [(2026, 12), (2027, 1), (2027, 2), (2027, 3), (2027, 4)]
    },
}


def main() -> None:
    session = requests.Session()
    RAW.mkdir(exist_ok=True)
    frozen = {}
    texts = {}
    for key, url in SOURCES.items():
        response = session.get(url, timeout=20)
        response.raise_for_status()
        body = response.content
        path = RAW / f"icba_{key}_20261206_agent.html"
        path.write_bytes(body)
        response.encoding = "utf-8" if key == "pqi" else response.apparent_encoding
        texts[key] = BeautifulSoup(response.text, "html.parser").get_text(" ", strip=True)
        frozen[key] = {
            "url": response.url,
            "raw_path": path.relative_to(ROOT).as_posix(),
            "sha256": hashlib.sha256(body).hexdigest(),
            "bytes": len(body),
            "http_status": response.status_code,
        }

    assert "2021-004248" in texts["pqi"]
    assert "국제커피바리스타협회" in texts["pqi"]
    assert "2025 2급 449 4,378 4,359 4,219" in texts["pqi"]
    assert "국제커피바리스타협회" in texts["issuer_home"]
    assert "2021-01-18" in texts["notice_january"]
    assert "2020-12-07" in texts["notice_december"]

    empty_months = []
    for key in sorted(k for k in SOURCES if k.startswith("calendar_")):
        html = (ROOT / frozen[key]["raw_path"]).read_bytes()
        decoded = html.decode("euc-kr", errors="replace")
        schedule = BeautifulSoup(decoded, "html.parser").select_one(".np_schedule")
        assert schedule is not None
        links = [a.get("href", "") for a in schedule.find_all("a")]
        assert len(links) == 2 and all("com_schedule_month=" in link for link in links)
        empty_months.append(key.removeprefix("calendar_").replace("_", "-"))

    audit = {
        "checked_at_kst": datetime.now(ZoneInfo("Asia/Seoul")).isoformat(timespec="seconds"),
        "qualification_id": "P:2021-004248",
        "qualification_name": "커피바리스타",
        "issuer": "주식회사 국제커피바리스타협회",
        "pqi_threshold_evidence": {"year": 2025, "grade": "2급", "acquirers": 4219},
        "status": "issuer_calendar_empty_stale_notices",
        "notice_dates": {"january": "2021-01-18", "december": "2020-12-07"},
        "empty_issuer_calendar_months": empty_months,
        "finding": "The issuer's current and early-2027 monthly calendars have only month-navigation links. Its January and December exam notices were posted in 2021 and 2020, respectively; neither supports a future exam event.",
        "future_exam_event_candidate_count": 0,
        "shared_db_modified": False,
        "sources": frozen,
    }
    output = ROOT / "audit_icba_no_future_exam_20261206_agent.json"
    output.write_text(json.dumps(audit, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"audit": output.name, "candidate_count": 0, "calendar_months": empty_months}, ensure_ascii=False))


if __name__ == "__main__":
    main()
