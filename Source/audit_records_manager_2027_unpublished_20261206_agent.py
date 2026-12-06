"""Capture the National Archives' currently published records manager schedule."""

from __future__ import annotations

import hashlib
import json
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import requests
from bs4 import BeautifulSoup


ROOT = Path(__file__).resolve().parent
URL = "https://www.archives.go.kr/next/newrecordsMngPro/recordsMngProInfo.do"
RAW = ROOT / "raw/archives_records_manager_schedule_20261206_agent.html"


def main() -> None:
    response = requests.get(URL, timeout=30)
    response.raise_for_status()
    RAW.parent.mkdir(exist_ok=True)
    RAW.write_bytes(response.content)
    text = BeautifulSoup(response.content, "html.parser").get_text(" ", strip=True)
    if "2026년도 시험정보" not in text or "2026. 4. 25." not in text:
        raise AssertionError("The current official 2026 exam section was not found")
    if "2027년도 시험정보" in text or "2027년도 기록물관리 전문요원시험 시행계획" in text:
        raise AssertionError("A 2027 exam section may now be published")
    checked_at = datetime.now(ZoneInfo("Asia/Seoul")).isoformat(timespec="seconds")
    audit = {
        "checked_at_kst": checked_at,
        "qualification_id": "NP:기록물관리전문요원",
        "official_schedule_url": URL,
        "raw_path": str(RAW.relative_to(ROOT)).replace("\\", "/"),
        "sha256": hashlib.sha256(response.content).hexdigest(),
        "size_bytes": len(response.content),
        "finding": "The official dedicated exam information page currently presents the 2026 cycle and no 2027 exam section.",
        "current_page_heading": "2026년도 시험정보",
        "year_2027_section_found": False,
        "display_status_label": "일정 공개 안됨",
        "future_exam_date_inferred": False,
        "limitation": "Only the dedicated National Archives exam page was checked; other notice channels or later updates can change this finding.",
    }
    note = {
        "checked_at_kst": checked_at,
        "scope": "국가기록원 기록물관리전문요원 자격증 시험 안내 전용 페이지 확인; 별도 공고 또는 업데이트 시 재확인 필요",
        "by_qualification": {
            "NP:기록물관리전문요원": {
                "url": URL,
                "label": "공식 출처",
                "kind": "official_notice",
                "note": "국가기록원 시험 안내 페이지는 현재 2026년도 일정까지만 게시합니다. 2027년도 시험 일정은 이 페이지에 아직 없습니다.",
                "status_label": "일정 공개 안됨",
            }
        },
    }
    (ROOT / "audit_records_manager_2027_unpublished_20261206_agent.json").write_text(
        json.dumps(audit, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    (ROOT / "source_note_records_manager_2027_unpublished_20261206_agent.json").write_text(
        json.dumps(note, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(json.dumps({"current_heading": "2026년도 시험정보", "year_2027_section_found": False}, ensure_ascii=False))


if __name__ == "__main__":
    main()
