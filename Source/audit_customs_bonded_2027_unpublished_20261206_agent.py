"""Validate the Customs notice-board search for a 2027 bonded-officer plan.

This is a point-in-time check of the official board, not an assertion about
future announcements or a substitute for any 2027 exam dates.
"""

from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

from bs4 import BeautifulSoup


ROOT = Path(__file__).resolve().parent
SNAPSHOT = ROOT / "raw/customs_bonded_notice_search_20261206_agent.html"
NOTES = ROOT / "source_note_customs_bonded_2027_unpublished_20261206_agent.json"
AUDIT = ROOT / "audit_customs_bonded_2027_unpublished_20261206_agent.json"
EXPECTED_SHA256 = "3ec5f5db0c9d3711accd0bef0afc6bf90ebe2838186b5e746ccd6e546bb63d68"
BOARD_URL = "https://www.customs.go.kr/kcs/na/ntt/selectNttList.do?bbsId=1364&mi=2895"
NOTICE_URL = "https://www.customs.go.kr/kcs/na/ntt/selectNttInfo.do?bbsId=1364&mi=2895&nttSn=10159866&nttSnUrl=74f6f6742f6801c26f4e542e63ee976a"
KST = timezone(timedelta(hours=9))
SEARCH_FORM = {
    "bbsId": "1364", "mi": "2895", "currPage": "1", "listCo": "50",
    "searchType": "sj", "searchValue": "보세사",
}


def validate_snapshot() -> dict:
    digest = hashlib.sha256(SNAPSHOT.read_bytes()).hexdigest()
    if digest != EXPECTED_SHA256:
        raise ValueError(f"Customs board snapshot changed: {digest}")
    soup = BeautifulSoup(SNAPSHOT.read_text(encoding="utf-8"), "html.parser")
    page = soup.get_text(" ", strip=True)
    count = re.search(r"전체\s*([\d,]+)\s*건", page)
    if not count or int(count.group(1).replace(",", "")) != 27:
        raise ValueError("Official board result count changed")
    entries = []
    for tr in soup.find_all("tr"):
        cells = [cell.get_text(" ", strip=True) for cell in tr.find_all("td")]
        if len(cells) >= 4 and "보세사" in cells[1]:
            entries.append({"title": cells[1], "posted_on": cells[3]})
    if len(entries) != 27 or any("2027" in item["title"] for item in entries):
        raise ValueError("Unexpected 2027 notice or missing search result")
    if entries[0]["title"] != "2026년도 보세사 자격시험 합격자 공고" \
            or entries[0]["posted_on"] != "2026.08.12":
        raise ValueError("Latest bonded-officer notice changed")
    if entries[1]["title"] != "2026년도 보세사 자격시험 시행계획 공고" \
            or entries[1]["posted_on"] != "2026.04.01":
        raise ValueError("Latest bonded-officer exam plan changed")
    return {"total_matches": 27, "latest_two": entries[:2],
            "year_2027_notice_count": 0}


def main() -> None:
    finding = validate_snapshot()
    checked = datetime.fromtimestamp(SNAPSHOT.stat().st_mtime, KST).isoformat(timespec="seconds")
    notes = {
        "checked_at_kst": checked,
        "scope": "관세청 공고 게시판의 제목 보세사 검색 결과만 확인; 새 공고가 나오면 다시 확인 필요",
        "by_qualification": {
            "NP:보세사": {
                "url": NOTICE_URL, "label": "공식 출처", "kind": "official_notice",
                "note": "관세청 보세사 공고 27건 중 최신은 2026년 시행계획과 합격자 공고입니다. 2027년 시험 일정은 아직 게시되지 않았습니다.",
                "status_label": "일정 공개 안됨",
            },
        },
    }
    audit = {
        "checked_at_kst": checked, "qualification_id": "NP:보세사",
        "board_url": BOARD_URL, "search_method": "POST",
        "search_form": SEARCH_FORM, "raw_path": str(SNAPSHOT.relative_to(ROOT)).replace("\\", "/"),
        "sha256": EXPECTED_SHA256, "finding": finding,
        "display_status_label": "일정 공개 안됨",
        "future_exam_date_inferred": False,
        "limitation": "This is an official board search as of the snapshot date, not proof no later announcement will appear.",
    }
    NOTES.write_text(json.dumps(notes, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    AUDIT.write_text(json.dumps(audit, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(finding, ensure_ascii=False))


if __name__ == "__main__":
    main()
