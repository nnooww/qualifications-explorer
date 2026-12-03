"""Reconcile official issuer checks with the private-b PQI identity audit."""

from __future__ import annotations

import json
import sqlite3
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent
AUDIT = ROOT / "audit_private_published_b_20261125.json"
DB = ROOT / "catalog.sqlite3"
KST = timezone(timedelta(hours=9))

# Exact additional issuer calendars and examination modes reviewed after the
# general URL probe. A link to a generic homepage is not evidence of no date.
REVIEWED = {
    "2008-0280": ("no_published_future_date_on_checked_calendar",
                  "http://www.kaim.co.kr/type6/usermagic/user_magic.php?fun=23",
                  "한자어능력 2026년 마지막 공고 회차 시험은 11월 21일. 2027년 회차는 이 일정표에 없음."),
    "2013-2420": ("no_published_future_date_on_checked_calendar",
                  "https://license.kofia.or.kr/examInfo/examInfo.do?selLicenseCd=FWM006",
                  "증권투자권유자문인력 공식 일정표의 2026년 마지막 회차는 10월 18일."),
    "2008-0307": ("no_published_future_date_on_checked_calendar",
                  "https://www.dataq.or.kr/www/accept/schedule.do",
                  "공식 페이지는 2026년도 일정만 표시. 저장된 데이터아키텍처 마지막 시험은 9월 19일."),
    "2008-0429": ("no_published_future_date_on_checked_calendar",
                  "https://www.pqi.or.kr/inf/qul/infQulBasDetail.do?qulId=584",
                  "PQI에 연결된 공식 2026년 공고 기준 시험은 8월 30일. 2027년 공고는 확인되지 않음."),
    "2018-003772": ("published_future_date_saved",
                  "https://kaeia.or.kr/bbs/board.php?bo_table=news&wr_id=481",
                  "2026년 12월 6일 1급·2급 필기·실기 4단계를 저장. 협회는 2027년 전체 일정을 12월 중 공지 예정이라고 명시."),
    "2021-002870": ("published_future_date_saved",
                  "https://www.khca.or.kr/community/notice.asp?idx=6125&mode=view",
                  "공식 2026 일정 이미지의 병원코디네이터 제92회 12월 6일 저장."),
    "2023-002556": ("center_reservation_or_on_demand",
                  "https://kyopyeong.com/currculum.php?idx=47090&subidx=19",
                  "발급기관은 온라인 출석 완료 후 상시시험으로 언제든 응시할 수 있다고 안내."),
    "2009-0207": ("center_reservation_or_on_demand",
                  "https://www.ekcdi.co.kr/html/notice/guide.php?bc_id=bbs_guide&mode=view&seq=7",
                  "교육과정 수료 후 희망 응시 일시를 선택하는 온라인 자격시험 방식."),
    "2017-001265": ("inaccessible",
                  "https://www.topasweb.com/user/subj/SubjSeqUserList.do?searchEduCategoryCd=DAAA03",
                  "항공발권 2급 센터별 온라인 시험 목록이 있으나 공식 페이지 직접 조회가 Cloudflare 403으로 차단되어 최신 날짜를 확정하지 못함."),
    "2023-006090": ("inaccessible",
                  "https://api.kutest.kr/tests/store/",
                  "통·번역사 시험 신청 API는 로그인 없는 조회에 401을 반환."),
    "2023-005987": ("official_calendar_not_located",
                  "https://kornft.org/exam/",
                  "발급기관 온라인 시험 시스템에서 공개된 종목별 고정 시행일은 찾지 못함."),
    "2008-0441": ("no_published_future_date_on_checked_calendar",
                  "https://www.kbi.or.kr/platformWeb/Qual.do?cmd=openPage&pageName=qualMain",
                  "한국금융연수원 공개 자격검정 화면은 2026년까지 표시하며 자산관리사 2026년 마지막 시험은 11월 14일."),
    "2010-0118": ("no_published_future_date_on_checked_calendar",
                  "https://www.kbi.or.kr/platformWeb/Qual.do?cmd=openPage&pageName=qualMain",
                  "한국금융연수원 공개 자격검정 화면에서 2027년 일정은 아직 제공되지 않음."),
    "2020-004060": ("no_published_future_date_on_checked_calendar",
                  "https://www.magicsem.co.kr/main/main.html",
                  "공식 메인 화면의 84회 뉴암산급수평가시험은 2026년 11월 21일이며 다음 고정일은 표시되지 않음."),
    "2018-003566": ("inaccessible",
                  "http://www.kobea.co.kr/bbs/board.php?bo_table=notice&wr_id=57",
                  "2026년 필기·실기 일정 공고 링크는 확인했으나 해당 공고 요청이 403으로 차단되어 날짜를 검증하지 못함."),
}


def main() -> None:
    audit = json.loads(AUDIT.read_text(encoding="utf-8"))
    now = datetime.now(KST)
    today = now.date().isoformat()
    with sqlite3.connect(DB) as connection:
        future_ids = {row[0] for row in connection.execute(
            "SELECT DISTINCT qualification_id FROM exam_event "
            "WHERE qualification_id IS NOT NULL AND exam_start IS NOT NULL "
            "AND COALESCE(exam_end,exam_start)>=?",
            (today,),
        )}
        source_counts = dict(connection.execute(
            "SELECT source_id,COUNT(*) FROM exam_event "
            "WHERE source_id IN (?,?) GROUP BY source_id",
            ("kaeia-erp-2026-dec-special", "khca-hospital-coordinator-2026-dec-r92"),
        ))
    for item in audit["items"]:
        number = item["registration_number"]
        probe = item["issuer_page_probe"]
        if number in REVIEWED:
            status, url, note = REVIEWED[number]
            item.update({"status": status, "reviewed_official_url": url,
                         "review_note": note})
        elif probe["status"].startswith("inaccessible") or probe["status"] == "no_public_issuer_website":
            item.update({"status": "inaccessible", "reviewed_official_url": probe.get("url"),
                         "review_note": f"Official issuer calendar could not be checked: {probe['status']}"})
        elif probe["status"] == "javascript_application_or_empty":
            item.update({"status": "official_calendar_not_accessible_from_public_page",
                         "reviewed_official_url": probe.get("url"),
                         "review_note": "Landing page has no server-rendered calendar; a future date was not verified."})
        else:
            item.update({"status": "official_calendar_not_located",
                         "reviewed_official_url": probe.get("url"),
                         "review_note": "Issuer page checked, but no qualification-specific fixed future exam date was verified."})
        item["has_saved_future_date_after_audit"] = item["qualification_id"] in future_ids
    status_counts = Counter(item["status"] for item in audit["items"])
    audit["finalized_at_kst"] = now.isoformat(timespec="seconds")
    audit["summary"] = {
        "qualifications_in_scope": len(audit["items"]),
        "pqi_identity_verified": sum(bool(item.get("identity_verified")) for item in audit["items"]),
        "issuer_pages_retrieved_by_probe": sum(
            item["issuer_page_probe"]["status"] == "issuer_page_retrieved_schedule_review_needed"
            for item in audit["items"]),
        "status_counts": dict(status_counts),
        "qualifications_with_saved_future_date_after_audit": sum(
            item["has_saved_future_date_after_audit"] for item in audit["items"]),
        "qualifications_still_without_saved_future_date": sum(
            not item["has_saved_future_date_after_audit"] for item in audit["items"]),
        "new_verified_future_event_rows": sum(source_counts.values()),
        "new_event_source_counts": source_counts,
    }
    AUDIT.write_text(json.dumps(audit, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(audit["summary"], ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
