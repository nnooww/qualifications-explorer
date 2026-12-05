"""Capture primary-source evidence for an eighth high-acquisition PQI cohort.

This script reads the shared catalog in read-only mode. It never imports dates.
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

from audit_private_fourth10_20261205_agent import row_value
from audit_private_seventh10_20261205_agent import fetch


ROOT = pathlib.Path(__file__).resolve().parent
IDS = (
    "P:2008-0013", "P:2019-003839", "P:2008-0429",
    "P:2018-005340", "P:2015-001256", "P:2017-003336",
    "P:2023-001378", "P:2024-004478", "P:2021-004929",
    "P:2014-4410",
)
OFFICIAL = {
    "kita_exam": "https://newtradecampus.kita.net/page/user_certificate_exam1",
    "moms_notice": "https://momsbodycare.com/bbs/board.php?bo_table=notice",
    "bookplays_courses": "http://www.bookplays.com/main/?skin=22.html",
    "kshu_education": "https://www.kshu.or.kr/bbs/board.php?bo_table=education_02",
    "korea_edu_roasting": "https://www.korea-edu.net/home/curriculum/info.php?item=519",
    "skiprope_training": "http://skiprope.co.kr/index.php?menu=training&sub=1",
}
OFFICIAL_BY_ID = {
    "P:2008-0013": "kita_exam",
    "P:2019-003839": "moms_notice",
    "P:2018-005340": "bookplays_courses",
    "P:2015-001256": "kshu_education",
    "P:2017-003336": "korea_edu_roasting",
    "P:2021-004929": "skiprope_training",
    "P:2014-4410": "kshu_education",
}
NOTES = {
    "P:2008-0013": (
        "last_round_past_next_round_unpublished",
        "The issuing KITA exam page still shows round 67 on 2026-11-28 and its planned result announcement on 2026-12-04. Both dates are past on 2026-12-05. It contains no dated 2027/2028 round.",
    ),
    "P:2019-003839": (
        "issuer_notice_no_future_exam_day",
        "The issuer's public notices do not announce a 2026-12-05-or-later exam day for this registration. Training/course openings are not certificate exam dates.",
    ),
    "P:2008-0429": (
        "pqi_pdf_link_download_denied_issuer_site_timeout",
        "PQI links only a 2026 issuer exam PDF. Its download endpoint returned HTTP 401 during this audit and the issuer's cica.or.kr site timed out. Thus the PDF's remaining result dates, if any, could not be verified; no 2027/2028 date is known from the accessible primary pages.",
    ),
    "P:2018-005340": (
        "issuer_course_dates_not_exam_dates",
        "The bookplay association lists class sessions but no separately dated future examination for this exact registration. Some classes occur in December 2026; their dates were excluded.",
    ),
    "P:2015-001256": (
        "issuer_education_board_no_exact_exam_day",
        "The safety alliance's education board did not publish a future sitting tied to 안전요원 registration 2015-001256. Safety training dates are not substituted for certificate exams.",
    ),
    "P:2017-003336": (
        "individual_online_assessment_no_common_day",
        "The training operator identifies registration 2017-003336 and issuing body. Its certificate assessment is online after individual course completion, without a shared exam day. Displayed sample dates are not a public sitting.",
    ),
    "P:2023-001378": (
        "issuer_homepage_unlisted_no_primary_calendar_found",
        "PQI lists no issuer homepage or exam schedule for this registration. Exact-issuer public searches found no primary 2026-12/2027/2028 calendar; similarly named English-reading products cannot establish this credential's date.",
    ),
    "P:2024-004478": (
        "issuer_homepage_unlisted_no_primary_calendar_found",
        "PQI lists no homepage or exam schedule for this 한국안전돌봄 registration. The same qualification name is used by many other issuers, whose calendars cannot be mapped here.",
    ),
    "P:2021-004929": (
        "issuer_training_dates_not_exam_dates",
        "The skip-rope association's training page shows no future qualification exam for registration 2021-004929. Training sessions and competitions are separate events.",
    ),
    "P:2014-4410": (
        "issuer_education_board_no_exact_exam_day",
        "The safety alliance's education board did not publish a future sitting tied to 인명구조 registration 2014-4410. Dates for national 수상구조사 or other lifeguard certificates are distinct.",
    ),
}


def one(q: dict, acquired: dict) -> dict:
    reg = q["registration_number"]
    pqi, html = fetch(
        acquired["detail_url"],
        f"private_eighth10_pqi_{reg.replace('-', '_')}_20261205_agent.html",
    )
    soup = bs4.BeautifulSoup(html, "html.parser")
    assert row_value(soup, "등록번호") == reg
    assert q["managing_body"] in row_value(soup, "자격발급기관")
    schedule = row_value(soup, "검정시행일정")
    assert bool(schedule) == (q["id"] == "P:2008-0429"), (q["id"], schedule)
    if schedule:
        assert "2026" in schedule and "신용관리사" in schedule
    pqi.update({
        "registration_matched": True,
        "issuer_name": q["managing_body"],
        "published_exam_schedule": schedule,
        "listed_homepage": row_value(soup, "홈페이지"),
    })
    source_key = OFFICIAL_BY_ID.get(q["id"])
    status, finding = NOTES[q["id"]]
    return {
        "qualification_id": q["id"],
        "name": q["name"],
        "issuer": q["managing_body"],
        "acquisitions_2025": acquired["list_count_2025"],
        "catalog_future_events": q["future_events"],
        "pqi_source": pqi,
        "issuer_source_key": source_key,
        "status": status,
        "finding": finding,
    }


def main() -> None:
    connection = sqlite3.connect(f"file:{ROOT / 'catalog.sqlite3'}?mode=ro", uri=True)
    connection.row_factory = sqlite3.Row
    acq_data = json.loads((ROOT / "audit_pqi_acquisition_2025.json").read_text(encoding="utf-8"))
    acquired = {row["registration_number"]: row for row in acq_data["details"]}
    qualifications = []
    for qid in IDS:
        row = connection.execute(
            "SELECT id,name,managing_body,status,registration_number FROM qualification WHERE id=?",
            (qid,),
        ).fetchone()
        assert row is not None, qid
        q = dict(row)
        assert q["status"] == "등록완료"
        assert acquired[q["registration_number"]]["list_count_2025"] > 1000
        q["future_events"] = connection.execute(
            "SELECT count(*) FROM exam_event WHERE qualification_id=? "
            "AND (exam_start>='2026-12-05' OR result_date>='2026-12-05')",
            (qid,),
        ).fetchone()[0]
        assert q["future_events"] == 0, (qid, q["future_events"])
        qualifications.append(q)
    connection.close()

    with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:
        futures = [pool.submit(one, q, acquired[q["registration_number"]]) for q in qualifications]
        checked = [future.result() for future in futures]

    official = {}
    for key, url in OFFICIAL.items():
        source, html = fetch(url, f"private_eighth10_{key}_20261205_agent.html")
        text = bs4.BeautifulSoup(html, "html.parser").get_text(" ", strip=True)
        if key == "kita_exam":
            assert "2026" in text and "2027" not in text
        elif key == "korea_edu_roasting":
            assert re.search(r"2017\s*-\s*003336", text) and "한국커피바리스타협의회" in text
        elif key == "bookplays_courses":
            assert "책놀이지도사" in text
        official[key] = source

    audit = {
        "checked_at_kst": dt.datetime.now(dt.timezone(dt.timedelta(hours=9))).isoformat(timespec="seconds"),
        "scope": "Eighth cohort of ten distinct current PQI private qualifications, 2025 acquisitions >1000, no saved event on/after 2026-12-05.",
        "checked_count": len(checked),
        "new_confirmed_exam_or_result_events": 0,
        "shared_db_modified": False,
        "official_sources": official,
        "access_failures": [
            {"url": "https://www.pqi.or.kr/cmm/fileDownload.do", "method": "POST", "source": "PQI 신용관리사 2026 시행 공고 attachment", "http_status": 401},
            {"url": "https://www.cica.or.kr/", "failure": "ConnectTimeout"},
        ],
        "checked": checked,
        "method_limit": "No missing date is inferred from courses, individual assessment, other issuers, a different qualification, or a 2026 file title alone. An empty page or access failure does not prove no future exam exists. 2025 acquisitions exceed 1000 and thus establish the lifetime total is above 1000, but may omit earlier years.",
    }
    output = ROOT / "audit_private_eighth10_20261205_agent.json"
    output.write_text(json.dumps(audit, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    for row in checked:
        p = ROOT / row["pqi_source"]["raw_path"]
        assert hashlib.sha256(p.read_bytes()).hexdigest() == row["pqi_source"]["sha256"]
    for source in official.values():
        p = ROOT / source["raw_path"]
        assert hashlib.sha256(p.read_bytes()).hexdigest() == source["sha256"]
    print(json.dumps({"audit": str(output), "checked": len(checked), "new_future_events": 0}, ensure_ascii=True))


if __name__ == "__main__":
    main()
