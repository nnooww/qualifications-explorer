"""Audit the published examination mode of four large private issuers.

The issuer rules below are provider-level evidence. They do not assert that
every course lacks an exception, and they do not create dated exam events.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path

import requests
from bs4 import BeautifulSoup


ROOT = Path(__file__).resolve().parent
DB = ROOT / "catalog.sqlite3"
OUTPUT = ROOT / "audit_large_private_issuer_modes_b_20261125.json"
KST = timezone(timedelta(hours=9))

SOURCES = {
    "ncs_my_class": {
        "url": "https://www.ncs.or.kr/sub2/myClass/myClass01.asp",
        "required_text": ["수강률이 60% 이상 되시면 시험응시 버튼을 클릭", "시험 점수 60점 이상"],
    },
    "kca_faq": {
        "url": "https://korea-kca.com/home/customer/faq.php",
        "required_text": ["언제든지 온라인에서 바로 시험응시가 가능", "출석률 60% 이상"],
    },
    "nile_faq": {
        "url": "https://nile-edu.net/home/customer/faq.php",
        "required_text": ["언제든지 온라인에서 바로 시험응시가 가능", "출석률 60% 이상"],
    },
    "ksap_ai_course": {
        "url": "https://ksap.kr/courses/ai-utilization-specialist/",
        "required_text": ["이론 시험 40분 제한시간내 20문항", "실기 과제 제출",
                          "2026-003897", "발급기관 한국자격검정진흥원"],
    },
    "nllc_faq": {
        "url": "https://nllc-edu.com/web/147?bcode=faq2&idx=406&page=2",
        "required_text": ["진도율과 관계없이", "시험 응시가 가능",
                          "일부 과목의 경우 이론 시험 없이 실습 과제 제출"],
    },
}

ISSUERS = (
    ("한국엔씨에스자격개발원(주)", ["ncs_my_class"],
     "learner_initiated_after_progress", "수강률 60% 달성 후 개인 강의실의 시험응시 버튼으로 응시"),
    ("(주)한국자격증협회", ["kca_faq"],
     "learner_initiated_online", "출석률 60% 달성 후 수강자별 온라인 시험"),
    ("한국자격검정진흥원", ["nile_faq", "ksap_ai_course"],
     "learner_initiated_online_or_assignment", "nile 사이트는 수강자별 온라인 응시, ksap 사이트는 과정별 온라인 이론시험과 실기 영상 과제 제출"),
    ("주식회사 국민평생교육원", ["nllc_faq"],
     "learner_initiated_online_or_assignment", "수강자별 온라인 응시, 일부 과정은 실습 과제 제출"),
)


def official_source(source_id: str, specification: dict) -> dict:
    response = requests.get(specification["url"], timeout=25)
    response.raise_for_status()
    raw = response.content
    page = BeautifulSoup(raw, "html.parser")
    text = page.get_text(" ", strip=True)
    for required in specification["required_text"]:
        if required not in text:
            raise ValueError(f"Official source {source_id} changed; missing {required!r}")
    path = ROOT / "raw" / f"large_private_b_{source_id}_20261125.html"
    path.write_bytes(raw)
    return {
        "url": specification["url"], "final_url": response.url,
        "raw_path": str(path.relative_to(ROOT)).replace("\\", "/"),
        "sha256": hashlib.sha256(raw).hexdigest(), "bytes": len(raw),
        "verified_phrases": specification["required_text"],
    }


def main() -> None:
    sources = {key: official_source(key, value) for key, value in SOURCES.items()}
    with sqlite3.connect(DB) as connection:
        connection.row_factory = sqlite3.Row
        all_rows = connection.execute(
            "SELECT id,name,grade,managing_body,registration_number,website "
            "FROM qualification WHERE family='private' AND status='등록완료' "
            "AND managing_body IN (?,?,?,?) ORDER BY managing_body,registration_number",
            tuple(issuer[0] for issuer in ISSUERS),
        ).fetchall()
        future_ids = {row[0] for row in connection.execute(
            "SELECT DISTINCT qualification_id FROM exam_event WHERE qualification_id IS NOT NULL "
            "AND exam_start IS NOT NULL AND COALESCE(exam_end,exam_start)>=?",
            (datetime.now(KST).date().isoformat(),),
        )}
    by_issuer = {}
    for row in all_rows:
        by_issuer.setdefault(row["managing_body"], []).append(dict(row))
    providers = []
    for name, source_ids, mode, explanation in ISSUERS:
        rows = by_issuer.get(name, [])
        if not rows or any(row["id"] != f"P:{row['registration_number']}" for row in rows):
            raise ValueError(f"PQI current registration identity missing or malformed for {name}")
        numbers = "\n".join(row["registration_number"] for row in rows)
        providers.append({
            "issuer": name, "current_registered_qualification_count": len(rows),
            "issuer_websites_in_pqi": dict(Counter(row["website"] for row in rows)),
            "registration_number_list_sha256": hashlib.sha256(numbers.encode("utf-8")).hexdigest(),
            "registration_number_examples": [row["registration_number"] for row in rows[:5]],
            "saved_future_qualification_count": sum(row["id"] in future_ids for row in rows),
            "official_source_ids": source_ids,
            "observed_mode": mode, "scope_note": explanation,
            "published_shared_fixed_date_found_on_checked_sources": False,
            "limitations": "기관의 공통 운영 안내를 확인한 결과이며 모든 개별 과정의 예외를 전수 검사한 것은 아님. 날짜가 기재된 별도 회차 공고는 정확한 등록번호를 대조해 별도 수집해야 함.",
        })
    # KSAP's course page itself prints this PQI registration number and issuer.
    sample = next((row for row in by_issuer["한국자격검정진흥원"]
                   if row["registration_number"] == "2026-003897"), None)
    if not sample or sample["name"] != "ai활용전문가":
        raise ValueError("KSAP official course registration does not match current PQI")
    result = {
        "checked_at_kst": datetime.now(KST).isoformat(timespec="seconds"),
        "scope": "Four issuers in the 2026-11-25 current PQI registration catalog; provider-level public examination procedures",
        "total_current_registered_qualifications_in_scope": len(all_rows),
        "verified_exact_course_identity_example": {
            "qualification_id": sample["id"], "name": sample["name"],
            "issuer": sample["managing_body"], "official_source_id": "ksap_ai_course",
        },
        "sources": sources, "providers": providers,
        "new_future_exam_events_imported": 0,
        "reason_no_import": "확인한 공식 안내는 개인별 응시 또는 과제 제출 방식이며 공통으로 공지된 실제 미래 시험일이 없음.",
    }
    OUTPUT.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"providers": len(providers), "qualifications": len(all_rows),
                      "sites": len(sources), "new_events": 0}, ensure_ascii=False))


if __name__ == "__main__":
    main()
