"""Audit ten more undated high-acquisition PQI credentials against issuer pages."""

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

from audit_private_fourth10_20261205_agent import row_value, snapshot


ROOT = pathlib.Path(__file__).resolve().parent
IDS = (
    "P:2021-004248", "P:2016-003237", "P:2016-003210",
    "P:2016-002635", "P:2016-003236", "P:2016-002714",
    "P:2017-001364", "P:2012-1118", "P:2018-005392",
    "P:2014-6226",
)


def pqi_one(q: dict, acq: dict) -> dict:
    reg = q["registration_number"]
    source, html = snapshot(
        acq["detail_url"],
        f"private_sixth10_pqi_{reg.replace('-', '_')}_20261205_agent.html",
    )
    soup = bs4.BeautifulSoup(html, "html.parser")
    assert row_value(soup, "등록번호") == reg
    assert q["managing_body"] in row_value(soup, "자격발급기관")
    schedule = row_value(soup, "검정시행일정")
    assert not schedule, (q["id"], schedule)
    source.update({
        "registration_matched": True,
        "issuer_name": q["managing_body"],
        "published_exam_schedule": schedule,
        "listed_homepage": row_value(soup, "홈페이지"),
    })
    return {
        "qualification_id": q["id"],
        "name": q["name"],
        "issuer": q["managing_body"],
        "acquisitions_2025": acq["list_count_2025"],
        "catalog_future_events": q["future_events"],
        "pqi_source": source,
    }


def icba_month(year: int, month: int) -> dict:
    url = (
        "http://icba.co.kr/default/mp3/mp3_sub2.php?sub=02"
        f"&com_schedule_year={year}&com_schedule_month={month}"
    )
    response = requests.get(url, timeout=30, headers={"User-Agent": "Mozilla/5.0"})
    response.raise_for_status()
    body = response.content
    path = ROOT / "raw" / f"private_sixth10_icba_{year}_{month:02d}_20261205_agent.html"
    path.write_bytes(body)
    html = body.decode("cp949", errors="replace")
    soup = bs4.BeautifulSoup(html, "html.parser")
    text = soup.get_text(" ", strip=True)
    assert f"{year}년 {month:02d}월" in text or f"{year}년 {month}월" in text
    cells = soup.select('td[id^="schedule"]')
    assert len(cells) >= 28
    unexpected = [cell for cell in cells if not re.fullmatch(r"\d*", cell.get_text(" ", strip=True)) or cell.find("a")]
    assert not unexpected, (year, month, [x.get_text(" ", strip=True) for x in unexpected[:3]])
    assert "(주)국제커피바리스타협회" in text
    return {
        "url": url,
        "raw_path": str(path.relative_to(ROOT)).replace("\\", "/"),
        "sha256": hashlib.sha256(body).hexdigest(),
        "bytes": len(body),
        "calendar_month": f"{year}-{month:02d}",
        "visible_exam_entries": 0,
        "page_encoding": "cp949",
    }


def main() -> None:
    connection = sqlite3.connect(f"file:{ROOT / 'catalog.sqlite3'}?mode=ro", uri=True)
    connection.row_factory = sqlite3.Row
    acquired_data = json.loads((ROOT / "audit_pqi_acquisition_2025.json").read_text(encoding="utf-8"))
    acquired = {row["registration_number"]: row for row in acquired_data["details"]}
    qrows = []
    for qid in IDS:
        q = connection.execute(
            "SELECT id,name,managing_body,status,website,registration_number FROM qualification WHERE id=?",
            (qid,),
        ).fetchone()
        assert q is not None, qid
        d = dict(q)
        assert d["status"] == "등록완료"
        assert acquired[d["registration_number"]]["list_count_2025"] > 1000
        d["future_events"] = connection.execute(
            "SELECT count(*) FROM exam_event WHERE qualification_id=? "
            "AND (exam_start>='2026-12-05' OR result_date>='2026-12-05')",
            (qid,),
        ).fetchone()[0]
        assert d["future_events"] == 0
        qrows.append(d)
    connection.close()
    with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:
        futures = [pool.submit(pqi_one, q, acquired[q["registration_number"]]) for q in qrows]
        checked = [future.result() for future in futures]
    by_id = {row["qualification_id"]: row for row in checked}

    previous = json.loads((ROOT / "audit_private_fourth10_20261205_agent.json").read_text(encoding="utf-8"))
    nile_notice = previous["shared_issuer_sources"][0]
    assert hashlib.sha256((ROOT / nile_notice["raw_path"]).read_bytes()).hexdigest() == nile_notice["sha256"]
    shared = [nile_notice]
    for qid in IDS[1:6]:
        by_id[qid]["status"] = "exact_issuer_calendar_unpublished"
        by_id[qid]["finding"] = "PQI calendar is blank. The PQI-listed issuer's public notice board has no exact-registration future exam notice. No current exact course page was confirmed; exam mode remains unverified."

    months = [(2026, 12)] + [(year, month) for year in (2027, 2028) for month in range(1, 13)]
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        futures = [pool.submit(icba_month, year, month) for year, month in months]
        calendars = [future.result() for future in futures]
    shared.extend(calendars)
    by_id["P:2021-004248"]["status"] = "issuer_calendar_empty_exact_exam_unverified"
    by_id["P:2021-004248"]["finding"] = "PQI calendar is blank. The same-named issuing company's public calendar shows no event in December 2026 or any month of 2027-2028. Its calendar does not label this PQI registration, so the qualification's exam mode is unverified."

    kca_urls = {
        "qualification_list": "https://www.kca-coffee.org/cms/FrCon/index.do?MENU_ID=400",
        "course_guide": "https://www.kca-coffee.org/cms/FrCon/index.do?MENU_ID=660",
        "homecafe_guide": "https://www.kca-coffee.org/cms/FrCon/index.do?MENU_ID=2060",
        "notices": "https://www.kca-coffee.org/cms/FrCon/index.do?MENU_ID=160",
    }
    kca = {}
    for key, url in kca_urls.items():
        source, html = snapshot(url, f"private_sixth10_kca_{key}_20261205_agent.html")
        text = bs4.BeautifulSoup(html, "html.parser").get_text(" ", strip=True)
        assert "(사)한국커피협회" in text
        assert not re.search(r"2027[.\-/]\d{1,2}[.\-/]\d{1,2}", text)
        kca[key] = source
        shared.append(source)
    kca_list = (ROOT / kca["qualification_list"]["raw_path"]).read_text(encoding="utf-8")
    assert "2018-005392" in kca_list and "2014-6225" in kca_list and "2014-6226" in kca_list
    for qid in ("P:2018-005392", "P:2014-6226"):
        by_id[qid]["issuer_sources"] = list(kca.values())
        by_id[qid]["status"] = "issuer_course_or_assessment_no_future_date"
        by_id[qid]["finding"] = "PQI calendar is blank. Issuer's qualification and course/assessment pages do not publish a 2026-12 or 2027/2028 exam or result day for this exact credential."
    by_id["P:2014-6226"]["registration_discrepancy"] = "The issuer's qualification table says 2014-6225 for 커피지도사2급, while its page footer says 2014-6226 and PQI registers 2014-6226. Neither was used to infer an exam date."

    ncook_urls = {
        "qualification_list": "http://www.ncook.or.kr/bbs/board.php?bo_table=bbs_1",
        "exam_information": "http://www.ncook.or.kr/bbs/board.php?bo_table=bbs_5",
        "notices": "http://www.ncook.or.kr/bbs/board.php?bo_table=bbs_7",
    }
    ncook = {}
    for key, url in ncook_urls.items():
        source, html = snapshot(url, f"private_sixth10_ncook_{key}_20261205_agent.html")
        text = bs4.BeautifulSoup(html, "html.parser").get_text(" ", strip=True)
        assert "한국식음료외식조리교육협회" in text
        ncook[key] = source
        shared.append(source)
    assert "2012-1118" in (ROOT / ncook["qualification_list"]["raw_path"]).read_text(encoding="utf-8")
    by_id["P:2012-1118"]["issuer_sources"] = list(ncook.values())
    by_id["P:2012-1118"]["status"] = "exact_issuer_calendar_unpublished"
    by_id["P:2012-1118"]["finding"] = "Issuer's current qualification list identifies registration 2012-1118. Its exam information board contains old national exam information, not a dated 2026-12/2027/2028 카페바리스타 sitting; notices do not publish an exact future date."

    by_id["P:2017-001364"]["status"] = "issuer_calendar_unavailable"
    by_id["P:2017-001364"]["finding"] = "PQI calendar is blank and lists no issuer website. No issuing-body official future exam or result notice for this registration was found; exam mode remains unverified."

    audit = {
        "checked_at_kst": dt.datetime.now(dt.timezone(dt.timedelta(hours=9))).isoformat(timespec="seconds"),
        "scope": "Sixth cohort of ten distinct current PQI private qualifications, 2025 acquisitions >1000, no saved event on/after 2026-12-05.",
        "checked_count": len(checked),
        "new_confirmed_exam_or_result_events": 0,
        "shared_db_modified": False,
        "shared_issuer_sources": shared,
        "checked": checked,
        "method_limit": "PQI and issuer calendar blanks do not prove no exam exists. A training date or unrelated barista grade cannot be used for a different registration. Annual issuer-reported acquisitions are not all-time distinct holders; 2025 count >1000 implies cumulative >1000 if accurate.",
    }
    path = ROOT / "audit_private_sixth10_20261205_agent.json"
    path.write_text(json.dumps(audit, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"audit": str(path), "checked": len(checked), "icba_months": len(calendars), "new_future_events": 0}, ensure_ascii=True))


if __name__ == "__main__":
    main()
