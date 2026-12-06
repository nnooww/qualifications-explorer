"""Capture official evidence that the next clinical dietitian exam is unpublished.

This is a read-only web capture. It does not alter the qualification database.
"""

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
BASE = "https://www.kidee2011.or.kr"
SCHEDULE_URL = BASE + "/php/03_test_2.php"
NOTICE_URL = BASE + "/board/index.php"
EXPECTED_STATEMENT = "다음 시험일정은 추후 본 홈페이지를 통해 공지될 예정입니다."


def get_snapshot(url: str, name: str, params: dict[str, str] | None = None) -> tuple[dict, BeautifulSoup]:
    response = requests.get(url, params=params, timeout=30)
    response.raise_for_status()
    body = response.content
    path = RAW / name
    path.write_bytes(body)
    return (
        {
            "url": response.url,
            "raw_path": str(path.relative_to(ROOT)).replace("\\", "/"),
            "sha256": hashlib.sha256(body).hexdigest(),
            "size_bytes": len(body),
        },
        BeautifulSoup(body, "html.parser"),
    )


def titles(page: BeautifulSoup) -> list[str]:
    return [a.get_text(" ", strip=True) for a in page.find_all("a", href=True) if "mode=view" in a["href"]]


def main() -> None:
    RAW.mkdir(exist_ok=True)
    checked_at = datetime.now(ZoneInfo("Asia/Seoul")).isoformat(timespec="seconds")
    schedule, schedule_page = get_snapshot(
        SCHEDULE_URL, "kidee_clinical_dietitian_schedule_20261206_agent.html"
    )
    schedule_text = schedule_page.get_text(" ", strip=True)
    if EXPECTED_STATEMENT not in schedule_text:
        raise AssertionError("The official schedule page no longer says the next exam is forthcoming")

    searches: list[dict] = []
    for term, filename in (
        ("2027", "kidee_clinical_dietitian_notice_2027_search_20261206_agent.html"),
        ("제16회", "kidee_clinical_dietitian_notice_round16_search_20261206_agent.html"),
    ):
        params = {
            "boardid": "hz_board_notice",
            "mode": "list",
            "cat_no": "",
            "sWhere": "subject",
            "search_str": term,
        }
        snapshot, page = get_snapshot(NOTICE_URL, filename, params)
        found = titles(page)
        if any("임상영양사" in title and "자격시험" in title for title in found):
            raise AssertionError(f"Potential clinical dietitian exam notice found for {term}")
        searches.append({**snapshot, "search_params": params, "result_titles": found})

    audit = {
        "checked_at_kst": checked_at,
        "qualification_id": "NP:임상영양사",
        "finding": "The official exam schedule page says the next exam schedule will be announced later; notice-title searches for 2027 and round 16 found no clinical dietitian exam notice.",
        "schedule_page": {**schedule, "quoted_official_statement": EXPECTED_STATEMENT},
        "official_notice_title_searches": searches,
        "display_status_label": "일정 공개 안됨",
        "future_exam_date_inferred": False,
        "limitation": "Only the official schedule page and notice titles were checked at the snapshot time; a later announcement may change the status.",
    }
    note = {
        "checked_at_kst": checked_at,
        "scope": "한국영양교육평가원 시험일정 및 응시안내와 공지사항 제목의 2027·제16회 검색 결과 확인; 후속 공고가 나오면 재확인 필요",
        "by_qualification": {
            "NP:임상영양사": {
                "url": SCHEDULE_URL,
                "label": "공식 출처",
                "kind": "official_notice",
                "note": "한국영양교육평가원은 다음 시험일정을 추후 홈페이지에서 공지한다고 안내합니다. 2027년 제16회 시험 공고는 현재 확인되지 않습니다.",
                "status_label": "일정 공개 안됨",
            }
        },
    }
    (ROOT / "audit_clinical_dietitian_2027_unpublished_20261206_agent.json").write_text(
        json.dumps(audit, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    (ROOT / "source_note_clinical_dietitian_2027_unpublished_20261206_agent.json").write_text(
        json.dumps(note, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(json.dumps({"status": "일정 공개 안됨", "searches": [{"term": x["search_params"]["search_str"], "titles": len(x["result_titles"])} for x in searches]}, ensure_ascii=False))


if __name__ == "__main__":
    main()
