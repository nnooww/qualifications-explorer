"""Pin HUFS's 2027 FLEX notice and PQI volume evidence for six languages.

German listening/reading and all speaking/writing registrations are excluded.
Shared catalog is opened read-only.
"""

from __future__ import annotations

import concurrent.futures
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
AUDIT_PATH = ROOT / "audit_hufs_flex_2027_six_agent.json"
NOTICE_URL = "https://hufspain.hufs.ac.kr/bbs/flex/2695/275001/artclView.do"
ISSUER = "한국외국어대학교"
QUALIFICATIONS = {
    "P:2008-0238": ("FLEX영어(듣기/읽기)", "390", "영어"),
    "P:2008-0220": ("FLEX중국어(듣기/읽기)", "372", "중국어"),
    "P:2008-0219": ("FLEX일본어(듣기/읽기)", "371", "일본어"),
    "P:2008-0241": ("FLEX프랑스어(듣기/읽기)", "393", "프랑스어"),
    "P:2008-0237": ("FLEX러시아(듣기/읽기)", "389", "러시아어"),
    "P:2008-0239": ("FLEX스페인어(듣기/읽기)", "391", "스페인어"),
}
DEFERRED = {"P:2008-0240": ("FLEX독일어(듣기/읽기)", "392", "독일어")}


def save(url: str, name: str) -> tuple[dict, str]:
    r = requests.get(url, timeout=30, headers={"User-Agent": "Mozilla/5.0"})
    r.raise_for_status()
    body = r.content
    path = RAW / name
    path.write_bytes(body)
    return {
        "url": url,
        "raw_path": str(path.relative_to(ROOT)).replace("\\", "/"),
        "sha256": hashlib.sha256(body).hexdigest(),
        "bytes": len(body),
        "http_status": r.status_code,
        "encoding": "utf-8",
    }, body.decode("utf-8", errors="replace")


def pqi_one(entry: tuple[str, tuple[str, str, str]]) -> dict:
    qid, (name, detail_id, language) = entry
    reg = qid[2:]
    url = f"https://www.pqi.or.kr/inf/qul/infQulBasDetail.do?qulId={detail_id}"
    source, html = save(url, f"hufs_flex_pqi_{reg.replace('-', '_')}_20261206_agent.html")
    soup = bs4.BeautifulSoup(html, "html.parser")
    assert row_value(soup, "등록번호") == reg
    assert ISSUER in row_value(soup, "자격발급기관")
    assert name in soup.get_text(" ", strip=True)
    rows = []
    for tr in soup.select("#grdStatTb tbody tr"):
        cells = [td.get_text(" ", strip=True) for td in tr.find_all("td", recursive=False)]
        if len(cells) == 7 and cells[0].isdigit():
            rows.append({
                "year": int(cells[0]),
                "grade": cells[1],
                "acquisitions": int(cells[5].replace(",", "")),
            })
    prior = [row for row in rows if row["year"] < 2025 and row["acquisitions"] > 1000]
    evidence = max(prior, key=lambda row: row["acquisitions"], default=None)
    return {
        "qualification_id": qid,
        "name": name,
        "language": language,
        "issuer": ISSUER,
        "registration_number": reg,
        "pqi_source": source,
        "prior_single_grade_annual_over_1000": evidence,
        "prior_annual_max": max((row["acquisitions"] for row in rows if row["year"] < 2025), default=0),
        "2025_grade_total": sum(row["acquisitions"] for row in rows if row["year"] == 2025),
    }


def parse_rounds(notice_html: str) -> list[dict]:
    soup = bs4.BeautifulSoup(notice_html, "html.parser")
    text = soup.get_text(" ", strip=True)
    assert "2027년 FLEX 정기시험 안내" in text
    assert all(language in text for _, _, language in QUALIFICATIONS.values())
    assert "독일어" in text and "2025" in text and "한국외국어대학교" in text
    korean = next(table for table in soup.find_all("table") if
                  "2027.05.30" in table.get_text(" ", strip=True) and
                  "구분" in table.get_text(" ", strip=True))
    rows = []
    for tr in korean.find_all("tr"):
        cells = [c.get_text(" ", strip=True) for c in tr.find_all(["th", "td"], recursive=False)]
        if len(cells) != 5 or not re.fullmatch(r"[12]\s*회", cells[0]):
            continue
        round_number = int(cells[0][0])
        reg = re.findall(r"(\d\d)\.(\d\d)\.", cells[1])
        exam = re.search(r"(2027)\.(\d\d)\.(\d\d)\.", cells[2])
        result = re.search(r"(\d\d)\.(\d\d)\.", cells[3])
        assert len(reg) == 2 and exam and result, cells
        reg_start = dt.date(2027, int(reg[0][0]), int(reg[0][1]))
        reg_end = dt.date(2027, int(reg[1][0]), int(reg[1][1]))
        exam_day = dt.date(int(exam[1]), int(exam[2]), int(exam[3]))
        result_day = dt.date(2027, int(result[1]), int(result[2]))
        assert reg_start <= reg_end < exam_day < result_day
        assert exam_day.weekday() == 6 and result_day.weekday() == 4
        rows.append({
            "round": round_number,
            "registration_start": reg_start.isoformat(),
            "registration_end": reg_end.isoformat(),
            "exam_date": exam_day.isoformat(),
            "result_date": result_day.isoformat(),
            "official_row": cells,
        })
    assert [(r["exam_date"], r["result_date"]) for r in rows] == [
        ("2027-05-30", "2027-06-11"),
        ("2027-11-07", "2027-11-19"),
    ]
    assert [r["registration_start"] for r in rows] == ["2027-04-22", "2027-09-30"]
    return rows


def main() -> None:
    RAW.mkdir(exist_ok=True)
    connection = sqlite3.connect(f"file:{ROOT / 'catalog.sqlite3'}?mode=ro", uri=True)
    for qid, (name, _, _) in {**QUALIFICATIONS, **DEFERRED}.items():
        row = connection.execute(
            "SELECT name,managing_body,status,registration_number,accredited FROM qualification WHERE id=?", (qid,)
        ).fetchone()
        assert row == (name, ISSUER, "등록완료", qid[2:], "공인"), (qid, row)
        future = connection.execute(
            "SELECT count(*) FROM exam_event WHERE qualification_id=? "
            "AND (exam_start>='2026-12-06' OR result_date>='2026-12-06')", (qid,)
        ).fetchone()[0]
        assert future == 0, (qid, future)
    connection.close()
    notice, html = save(NOTICE_URL, "hufs_flex_2027_issuer_notice_20261206_agent.html")
    rounds = parse_rounds(html)
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        checked = list(pool.map(pqi_one, [*QUALIFICATIONS.items(), *DEFERRED.items()]))
    eligible = [row for row in checked if row["qualification_id"] in QUALIFICATIONS]
    german = next(row for row in checked if row["qualification_id"] in DEFERRED)
    assert len(eligible) == 6 and all(row["prior_single_grade_annual_over_1000"] for row in eligible)
    assert german["prior_single_grade_annual_over_1000"] is None
    audit = {
        "checked_at_kst": dt.datetime.now(dt.timezone(dt.timedelta(hours=9))).isoformat(timespec="seconds"),
        "official_notice": notice,
        "rounds": rounds,
        "eligible_listening_reading": eligible,
        "eligible_future_events": 12,
        "deferred_german_listening_reading": german,
        "excluded_separate_registrations": "FLEX speaking/writing have their own 2025 registration numbers and do not inherit the six listening/reading qualification IDs. Their cumulative acquisition threshold has not been established.",
        "method_limit": "The Korean official table controls the second registration start date (09.30). The English translation contains a typographical 19.30. Examination and score dates come from the Korean issuer table. A prior single grade/year with >1000 acquisitions establishes a lifetime lower bound above 1000 without adding annual counts.",
        "shared_db_modified": False,
    }
    AUDIT_PATH.write_text(json.dumps(audit, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    for source in [notice, *(row["pqi_source"] for row in checked)]:
        assert hashlib.sha256((ROOT / source["raw_path"]).read_bytes()).hexdigest() == source["sha256"]
    print(json.dumps({"audit": str(AUDIT_PATH), "eligible": len(eligible), "future_events": 12, "german_deferred": True}, ensure_ascii=True))


if __name__ == "__main__":
    main()
