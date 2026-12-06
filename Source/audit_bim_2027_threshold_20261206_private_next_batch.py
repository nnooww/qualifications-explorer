"""Audit an issuer's 2027 BIM dates without importing below an unverified cumulative threshold."""

from __future__ import annotations

import hashlib
import json
import sqlite3
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from bs4 import BeautifulSoup


ROOT = Path(__file__).resolve().parent
RAW = ROOT / "raw" / "bim_2027_threshold_20261206_private_next_batch"
OUTPUT = ROOT / "audit_bim_2027_threshold_20261206_private_next_batch.json"
SOURCES = {
    "bim_schedule": "https://www.bimkorea.or.kr/exam/index.jsp",
    "bim_notice": "https://www.bimkorea.or.kr/board/read.jsp?code=bimnotice&id=11630",
    "bim_arch": "https://www.bimkorea.or.kr/qualification/archi.jsp",
    "bim_civil": "https://www.bimkorea.or.kr/qualification/civil.jsp",
    "bim_intro": "https://www.bimkorea.or.kr/intro/index.jsp",
    "bim_greeting": "https://www.bimkorea.or.kr/intro/greeting.jsp",
    "bim_registration_summary": "https://www.bimkorea.or.kr/bimedu/qualification.jsp",
    "bim_receipt": "https://www.bimkorea.or.kr/exam/receipt.jsp",
    "pqi_arch": "https://www.pqi.or.kr/inf/qul/infQulBasDetail.do?qulId=99651",
    "pqi_civil": "https://www.pqi.or.kr/inf/qul/infQulBasDetail.do?qulId=99520",
}
QUALIFICATIONS = {
    "arch": ("P:2022-005510", "BIM전문가(건축)"),
    "civil": ("P:2023-000709", "BIM전문가(토목)"),
}


def source(key: str) -> tuple[BeautifulSoup, dict]:
    path = RAW / f"{key}.html"
    blob = path.read_bytes()
    return BeautifulSoup(blob, "html.parser"), {
        "url": SOURCES[key],
        "raw_path": path.relative_to(ROOT).as_posix(),
        "sha256": hashlib.sha256(blob).hexdigest(),
        "bytes": len(blob),
    }


def acquisition_rows(soup: BeautifulSoup) -> list[dict]:
    table = soup.find("table", id="grdStatTb")
    assert table is not None
    rows = []
    for tr in table.select("tbody tr"):
        cells = [td.get_text(" ", strip=True) for td in tr.find_all("td", recursive=False)]
        assert len(cells) == 7, cells
        rows.append({
            "year": int(cells[0]),
            "grade": cells[1],
            "exam_count": int(cells[2].replace(",", "")),
            "applicants": int(cells[3].replace(",", "")),
            "examinees": int(cells[4].replace(",", "")),
            "acquirers": int(cells[5].replace(",", "")),
        })
    return rows


def issuer_rounds(soup: BeautifulSoup) -> list[dict]:
    table = next(
        table for table in soup.find_all("table")
        if table.find("caption") and table.find("caption").get_text(" ", strip=True) == "2027년도 시험일정"
    )
    rounds = []
    grade = None
    for tr in table.select("tbody tr"):
        cells = [td.get_text(" ", strip=True) for td in tr.find_all("td", recursive=False)]
        if len(cells) == 8:
            grade = cells.pop(0)
        assert grade in {"1급", "2급"} and len(cells) == 7, cells
        rounds.append({
            "grade": grade,
            "round": cells[0],
            "written_application": cells[1],
            "written_exam": cells[2],
            "written_result": cells[3],
            "practical_application": cells[4],
            "practical_exam": cells[5],
            "practical_result": cells[6],
        })
    assert len(rounds) == 6 and all("2027-" in r["written_exam"] for r in rounds)
    return rounds


def main() -> None:
    db = sqlite3.connect(f"file:{(ROOT / 'catalog.sqlite3').as_posix()}?mode=ro", uri=True)
    db.row_factory = sqlite3.Row
    schedule_soup, schedule_source = source("bim_schedule")
    schedule_text = schedule_soup.get_text(" ", strip=True)
    assert "BIM전문가(건축, 토목) 1급" in schedule_text
    assert "BIM전문가(건축, 토목) 2급" in schedule_text
    notice_soup, notice_source = source("bim_notice")
    notice = notice_soup.get_text(" ", strip=True)
    assert "2027년도 BIM전문가 시험일정 및 변경사항 안내" in notice
    assert "2026-12-04" in notice
    intro_soup, intro_source = source("bim_intro")
    intro = intro_soup.get_text(" ", strip=True)
    assert "BIM운용전문가 누적응시인원 약 2,700명, 누적자격취득 약 1,800명" in intro
    greeting_soup, greeting_source = source("bim_greeting")
    greeting = greeting_soup.get_text(" ", strip=True)
    assert "2023년도부터 건축과 토목분야 각각 3가지 등급" in greeting
    summary_soup, summary_source = source("bim_registration_summary")
    summary = summary_soup.get_text(" ", strip=True)
    for reg in ("2022-005510", "2023-000709", "2016-004267", "2016-005839"):
        assert reg in summary
    receipt_soup, receipt_source = source("bim_receipt")
    receipt = receipt_soup.get_text(" ", strip=True)
    for field in ("BIM전문가 2급(건축) 실기", "BIM전문가 2급(토목) 실기",
                  "BIM전문가 1급(건축) 면접", "BIM전문가 1급(토목) 면접"):
        assert field in receipt
    rounds = issuer_rounds(schedule_soup)
    findings = []
    for key, (qid, name) in QUALIFICATIONS.items():
        reg = qid.removeprefix("P:")
        pqi_soup, pqi_source = source(f"pqi_{key}")
        issuer_soup, qualification_source = source(f"bim_{key}")
        pqi_text = pqi_soup.get_text(" ", strip=True)
        issuer_text = issuer_soup.get_text(" ", strip=True)
        for text in (pqi_text, issuer_text):
            assert name in text and reg in text and "한국비아이엠학회" in text
            assert "1급" in text and "2급" in text and "3급" in text
        db_row = db.execute(
            "SELECT name, grade, managing_body, status FROM qualification WHERE id=?", (qid,)
        ).fetchone()
        assert db_row and db_row["name"] == name and db_row["status"] == "등록완료"
        assert "한국비아이엠학회" in db_row["managing_body"]
        future_count = db.execute(
            "SELECT COUNT(*) FROM exam_event WHERE qualification_id=? "
            "AND COALESCE(exam_end,exam_start)>='2026-12-06'", (qid,)
        ).fetchone()[0]
        assert future_count == 0
        rows = acquisition_rows(pqi_soup)
        reported_sum = sum(row["acquirers"] for row in rows)
        assert {row["year"] for row in rows} == {2023, 2024}
        assert reported_sum == {"arch": 490, "civil": 661}[key]
        assert reported_sum < 1000
        findings.append({
            "qualification_id": qid,
            "registration_number": reg,
            "name": name,
            "issuer": db_row["managing_body"],
            "joint_issuer": "(주)한솔아카데미",
            "registered_grades": db_row["grade"],
            "scheduled_grades": ["1급", "2급"],
            "third_grade_status": "개발 중, 2027 schedule absent",
            "pq_i_reported_years": [2023, 2024],
            "pqi_reported_acquirer_rows": rows,
            "sum_of_reported_year_grade_acquirers": reported_sum,
            "official_cumulative_acquirers_over_1000_verified": False,
            "threshold_reason": "PQI only displays 2023/2024 year-grade rows here; 2025/2026 and an official lifetime cumulative count are absent. The issuer's approximately 1,800 lifetime figure is explicitly for the pre-2023 BIM운용전문가 system and cannot be assigned to this separate registration. The partial sum cannot prove a lifetime total below or above 1,000.",
            "schedule_scope_note": "The 2027 schedule page explicitly describes its 1급 and 2급 criteria as BIM전문가(건축, 토목). The issuer's 2026 receipt list displays both fields separately; the 2027 calendar table itself lists grade-level rounds without field-specific rows.",
            "recommended_action": "Hold import pending issuer/PQI proof that this exact registration has over 1,000 cumulative acquirers; verify that the shared grade calendar applies to this field.",
            "new_importable_exam_events": 0,
            "pqi_source": pqi_source,
            "issuer_qualification_source": qualification_source,
        })
    audit = {
        "checked_at_kst": datetime.now(ZoneInfo("Asia/Seoul")).isoformat(timespec="seconds"),
        "scope": "Two distinct registered BIM credentials with an exact 2027 issuer calendar but no verified lifetime acquirer threshold",
        "checked_count": len(findings),
        "future_issuer_grade_rounds": rounds,
        "issuer_schedule_source": schedule_source,
        "issuer_notice_source": notice_source,
        "issuer_intro_legacy_cumulative_source": intro_source,
        "issuer_greeting_field_split_source": greeting_source,
        "issuer_registration_summary_source": summary_source,
        "issuer_2026_receipt_field_examples_source": receipt_source,
        "qualification_findings": findings,
        "new_importable_exam_events": 0,
        "shared_db_modified": False,
    }
    OUTPUT.write_text(json.dumps(audit, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"audit": OUTPUT.name, "checked": len(findings), "2027_grade_rounds": len(rounds), "importable": 0}, ensure_ascii=False))


if __name__ == "__main__":
    main()
