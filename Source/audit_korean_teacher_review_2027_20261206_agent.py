"""Capture and verify the official 2027 Korean-language-teacher review plan.

This is a personal qualification review, not a common certification exam. The
script intentionally creates no exam events and does not modify the catalog.
"""

from __future__ import annotations

import hashlib
import json
import sys
from datetime import datetime, timezone, timedelta
from pathlib import Path

import fitz
import requests
from bs4 import BeautifulSoup


ROOT = Path(__file__).resolve().parent
RAW_DIR = ROOT / "raw" / "korean_teacher_review_2027_20261206_agent"
AUDIT_PATH = ROOT / "audit_korean_teacher_review_2027_20261206_agent.json"
NOTICE_URL = "https://klp.korean.go.kr/certif/inform/35632"
STATS_PAGE_URL = "https://klp.korean.go.kr/certif/reference/35479"
STATS_PDF_URL = (
    "https://klp.korean.go.kr/certif/file/download?"
    "fileNo=11069&bigCate=board&cate=reference"
)
FILES = (
    ("notice.html", NOTICE_URL),
    ("statistics_page.html", STATS_PAGE_URL),
    ("statistics_2026_11.pdf", STATS_PDF_URL),
)


def source_text(raw: bytes) -> str:
    html = raw.decode("utf-8")
    return " ".join(BeautifulSoup(html, "html.parser").stripped_strings)


def verify() -> dict:
    audit = json.loads(AUDIT_PATH.read_text(encoding="utf-8"))
    for item in audit["official_snapshots"]:
        raw = (ROOT / item["raw_path"]).read_bytes()
        assert hashlib.sha256(raw).hexdigest() == item["sha256"]
        assert len(raw) == item["bytes"]

    notice = source_text((RAW_DIR / "notice.html").read_bytes())
    assert "2027 년도 한국어교원 자격 부여 ( 개인 자격 심사 ) 일정" in notice
    assert "심사 신청 접수 2027. 3. 3." in notice
    assert "2027. 8. 25." in notice
    assert "2027. 12. 3." in notice
    assert "심사 결과 발표 2027. 5. 7." in notice
    assert "2027. 11. 5." in notice
    assert "2028. 2. 4." in notice
    assert "대학 등의 교육과정 및 교과목 확인 ( 양성기관 심사 )" in notice

    stats = source_text((RAW_DIR / "statistics_page.html").read_bytes())
    assert "한국어교원 자격 취득자 통계(2026년 11월 현재)" in stats
    pdf = fitz.open(RAW_DIR / "statistics_2026_11.pdf")
    assert len(pdf) == 1
    pdf_text = pdf[0].get_text()
    assert "누적(명)" in pdf_text
    assert "115,909" in pdf_text
    assert "12,083" in pdf_text
    return audit


def capture() -> None:
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    snapshots = []
    for filename, url in FILES:
        response = requests.get(url, timeout=30)
        response.raise_for_status()
        raw = response.content
        (RAW_DIR / filename).write_bytes(raw)
        snapshots.append(
            {
                "raw_path": (RAW_DIR / filename).relative_to(ROOT).as_posix(),
                "url": url,
                "sha256": hashlib.sha256(raw).hexdigest(),
                "bytes": len(raw),
                "status_code": response.status_code,
            }
        )

    now = datetime.now(timezone(timedelta(hours=9))).isoformat(timespec="seconds")
    audit = {
        "checked_at_kst": now,
        "qualification_id": "NP:한국어교원",
        "official_snapshots": snapshots,
        "source_notice": {
            "title": "2027년 한국어교원 자격 심사 일정 공고",
            "issuer": "국립국어원",
            "publication_date": "2026-12-04",
            "notice_number": "국립국어원 공고 제2026-196호",
            "scope": "개인 자격심사, 모든 한국어교원 취득 경로의 공통 시험 아님",
            "personal_review_rounds": [
                {"round": 1, "application_start": "2027-03-03", "application_end": "2027-03-10", "result": "2027-05-07"},
                {"round": 2, "application_start": "2027-08-25", "application_end": "2027-09-01", "result": "2027-11-05"},
                {"round": 3, "application_start": "2027-12-03", "application_end": "2027-12-10", "result": "2028-02-04"},
            ],
            "excluded_section": "대학 등의 교육과정 및 교과목 확인: 양성기관 심사로 개인 자격과 다름",
        },
        "acquirer_threshold_evidence": {
            "source": "국립국어원 한국어교원 자격 취득자 통계(2026년 11월 기준)",
            "pdf_page": 1,
            "cumulative_acquirers": 115909,
            "single_2026_grade_2_acquirers": 12083,
            "threshold_1000_met": True,
            "interpretation": "공식 표의 누적 취득자 수 115,909명. 중복 우려와 무관하게 2026년 2급 한 등급만 12,083명.",
        },
        "new_verified_2027_exam_dates": [],
        "database_written": False,
        "reason_no_exam_import": "공고는 자격 부여 서류심사 일정이며 공통 시험일을 제시하지 않음.",
        "existing_note_file": "national_secondhalf_display_notes_20261125.json",
    }
    AUDIT_PATH.write_text(json.dumps(audit, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    verify()


if __name__ == "__main__":
    if "--verify" not in sys.argv:
        capture()
    else:
        verify()
    print(json.dumps({"audit": AUDIT_PATH.name, "verified": True}, ensure_ascii=False))
