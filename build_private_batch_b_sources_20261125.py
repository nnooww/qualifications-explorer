"""Build cautious issuer guidance for five audited PQI private issuers."""

from __future__ import annotations

import hashlib
import json
import sqlite3
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path

from bs4 import BeautifulSoup


ROOT = Path(__file__).resolve().parent
INPUT = ROOT / "audit_private_batch_b_20261125.json"
OUTPUT = ROOT / "private_batch_b_schedule_sources_20261125.json"
SITE_AUDIT = ROOT / "audit_private_batch_b_issuer_sites_20261125.json"
KST = timezone(timedelta(hours=9))
EXPECTED_COUNTS = {
    "(주)핵심인재개발원": 88,
    "사단법인 나눔고용복지재단": 83,
    "주식회사 365직무교육원": 79,
    "지역사회플랫폼": 87,
    "한국심리상담복지교육개발원": 81,
}
OFFICIAL_PAGES = [
    {
        "issuer": "(주)핵심인재개발원",
        "url": "https://m.blog.naver.com/coretalent21",
        "raw": "raw/private_b_coretalent_blog_20261125.html",
        "sha256": "1987ce7d894efb4d3088b2af562fd546dfc6a73a1316431132a2bd92a74890ef",
        "required": ("핵심인재평생교육원", "컴퓨터, 원예활동"),
    },
    {
        "issuer": "사단법인 나눔고용복지재단",
        "url": "https://nanumfoundation.org/news/notice",
        "raw": "raw/private_b_nanum_notice_20261125.html",
        "sha256": "6e037d8f0ebf68aecfbdbf98517f2b066c5a09a6d9d6fb05f5274917d27a0c43",
        "required": ("나눔고용복지재단", "공지사항"),
    },
]


def main() -> None:
    audit = json.loads(INPUT.read_text(encoding="utf-8"))
    items = audit["items"]
    observed_counts = Counter(item["issuer"] for item in items)
    if dict(observed_counts) != EXPECTED_COUNTS:
        raise ValueError(f"Unexpected PQI issuer counts: {observed_counts}")
    if any(item["status"] == "pqi_detail_check_failed" for item in items):
        raise ValueError("PQI detail failures require review before source mapping")
    dated_or_text = [item for item in items if item["schedule_text"]]
    if dated_or_text:
        raise ValueError(f"PQI schedule text needs manual review: {dated_or_text[:3]}")
    with sqlite3.connect(ROOT / "catalog.sqlite3") as db:
        for item in items:
            row = db.execute(
                "SELECT name,managing_body,status FROM qualification WHERE id=?",
                (item["id"],),
            ).fetchone()
            if row != (item["name"], item["issuer"], "등록완료"):
                raise ValueError(f"PQI catalog identity changed: {item['id']}")

    pages = []
    for spec in OFFICIAL_PAGES:
        raw = (ROOT / spec["raw"]).read_bytes()
        if hashlib.sha256(raw).hexdigest() != spec["sha256"]:
            raise ValueError(f"Official site raw changed: {spec['raw']}")
        text = BeautifulSoup(raw.decode("utf-8"), "html.parser").get_text(" ", strip=True)
        if not all(term in text for term in spec["required"]):
            raise ValueError(f"Official site identity text missing: {spec['url']}")
        pages.append({key: spec[key] for key in ("issuer", "url", "raw", "sha256")})

    by_issuer = {
        "(주)핵심인재개발원": {
            "url": "https://m.blog.naver.com/coretalent21",
            "label": "PQI 등록 발급기관 블로그",
            "kind": "issuer_home",
            "status_label": "기관 게시물 확인",
            "note": "PQI 등록번호와 발급기관을 확인했습니다. PQI 검정시행일정에는 날짜가 없고, 등록된 기관 블로그의 공개 첫 화면에서도 이 종목의 향후 시험일은 확인되지 않았습니다. 일부 PQI 자격의 옛 일정 링크도 접속되지 않아 기관 게시물에서 등록번호별 최신 공고를 확인해야 합니다.",
        },
        "사단법인 나눔고용복지재단": {
            "url": "https://nanumfoundation.org/news/notice",
            "label": "나눔고용복지재단 공식 공지",
            "kind": "issuer_home",
            "status_label": "종목별 공고 확인",
            "note": "PQI 등록번호와 발급기관을 확인했습니다. PQI 검정시행일정에는 날짜가 없고 일부 기록에는 현재 접속되지 않는 옛 일정 사이트 링크만 있습니다. 재단의 현재 공지 목록에서도 이 종목의 향후 시험일을 찾지 못했습니다. 시험 미시행을 뜻하지 않으므로 발급기관에 등록번호별 일정을 확인해야 합니다.",
        },
    }
    by_id = {}
    for item in items:
        issuer = item["issuer"]
        if issuer in by_issuer:
            continue
        if issuer == "한국심리상담복지교육개발원":
            kind = "provider_access_limited"
            note = ("PQI 상세에서 등록번호와 발급기관을 확인했지만 검정시행일정에는 날짜가 없습니다. "
                    "PQI에 등록된 기관 사이트 ksde.kr은 2026-11-25 현재 DNS 조회가 실패해 공식 공고를 확인하지 못했습니다. "
                    "시험 미시행을 뜻하지 않으므로 발급기관에 이 등록번호의 일정을 확인해야 합니다.")
        elif issuer in {"지역사회플랫폼", "주식회사 365직무교육원"}:
            kind = "pqi_registration"
            note = ("PQI 상세에서 이 등록번호와 발급기관을 확인했지만 검정시행일정에는 날짜가 없고 "
                    "기관 홈페이지 주소도 등록되어 있지 않습니다. 발급기관에 이 자격의 응시 방법과 일정을 확인해야 합니다.")
        else:
            raise ValueError(f"Unexpected issuer: {issuer}")
        by_id[item["id"]] = {
            "url": item["pqi_url"],
            "label": "PQI 등록정보",
            "kind": kind,
            "status_label": "기관 일정 확인 필요",
            "note": note,
        }

    result = {
        "checked_at_kst": datetime.now(KST).isoformat(timespec="seconds"),
        "scope": "418 exact current PQI registrations; source notes explain checked evidence, not absence of an exam",
        "by_private_issuer": by_issuer,
        "by_qualification": by_id,
    }
    OUTPUT.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    SITE_AUDIT.write_text(json.dumps({
        "checked_at_kst": result["checked_at_kst"],
        "official_pages": pages,
        "pqi_detail_archive_path": audit["archive_path"],
        "pqi_detail_archive_sha256": audit["archive_sha256"],
        "pqi_schedule_field_status_counts": audit["status_counts"],
        "issuer_website_access_limits": {
            "한국심리상담복지교육개발원": "ksde.kr and www.ksde.kr failed DNS lookup over HTTP and HTTPS",
            "지역사회플랫폼": "PQI issuer homepage field blank",
            "주식회사 365직무교육원": "PQI issuer homepage field blank",
            "(주)핵심인재개발원": "One PQI schedule-site link 배우기.net failed DNS; PQI-listed Naver blog loaded without a dated announcement on the first page",
            "사단법인 나눔고용복지재단": "36 PQI schedule-site links nanumgosi.kr failed DNS; 19 nanumedu.kr/application/guide.asp returned 404 and the domain now shows an unrelated property website; the current foundation notices did not identify a future qualification exam",
        },
        "future_exam_events_added": 0,
    }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"issuer_count": len(by_issuer), "qualification_count": len(by_id),
                      "future_exam_events_added": 0}, ensure_ascii=False))


if __name__ == "__main__":
    main()
