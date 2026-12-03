"""Build per-qualification official schedule links for the first 90 NP audit IDs.

The first 55 come from the individual issuer sweep. The additional 35 were
checked at the provider level; TS schedules found later override old portal
access-limit findings. No missing date is presented as proof of no exam.
"""

from __future__ import annotations

import json
import sqlite3
from collections import Counter
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo


ROOT = Path(__file__).resolve().parent
DEST = ROOT / "non_qnet_schedule_sources_firsthalf_20261125.json"
FIRST = json.loads((ROOT / "audit_national_first55_20261125.json").read_text(encoding="utf-8"))
OTHER = json.loads((ROOT / "audit_national_non_qnet_coverage_20261125.json").read_text(encoding="utf-8"))
DB = ROOT / "catalog.sqlite3"
SOURCE: dict[str, dict] = {}


def put(name: str, url: str, kind: str, note: str, status: str) -> None:
    qid = f"NP:{name}"
    if qid in SOURCE:
        raise ValueError(f"Duplicate official source note: {qid}")
    if not url.startswith("https://"):
        raise ValueError(f"Non-HTTPS issuer URL: {qid} {url}")
    if status == "다음 시험일 미발표":
        status = "다음 시험일 미확인"
    SOURCE[qid] = {
        "url": url, "label": "공식 출처", "kind": kind,
        "note": note.replace("·", ", "), "status_label": status,
    }


FIRST_STATUS = {
    "published_future_imported": ("official_notice", "공식 일정 확인"),
    "excluded_cumulative_at_or_below_1000": ("official_notice", "누적 취득 1,000명 이하"),
    "checked_2026_notice_past_no_future_exact_day_found": ("official_notice", "다음 시험일 미발표"),
    "provider_registration_exam_no_public_future_day_verified": ("issuer_exam_guide", "다음 시험일 미발표"),
    "training_issuance_or_provider_assessment_no_single_public_day": ("issuer_exam_guide", "기관별 교육, 평가 확인"),
    "military_qualification_no_public_exact_day_verified": ("issuer_exam_guide", "공개 일정 확인 필요"),
    "official_exam_day_not_found": ("issuer_exam_guide", "다음 시험일 미발표"),
    "issuer_exam_portal_inaccessible_future_day_unverified": ("issuer_exam_guide", "공식 일정 확인 필요"),
}
for row in FIRST["qualifications"]:
    kind, status = FIRST_STATUS[row["status"]]
    note = row["finding"]
    if row["status"] == "published_future_imported":
        note = (f"확인된 미래 시험일 {row['future_or_ongoing_event_rows_in_db']}건을 저장했습니다. "
                "회차, 응시자격, 접수 가능 여부와 변경 공고는 공식 출처에서 다시 확인해 주세요.")
    put(row["name"], row["official_url"], kind, note, status)

# The 2026-11-25 audit captured a timeout on the retired INSIS address.
# KIDI now links to this working portal; its annual table contains 2026 only.
for name in ("보험계리사", "보험중개사", "손해사정사"):
    SOURCE[f"NP:{name}"].update({
        "url": "https://certi.kidi.or.kr:10443/exam/exam-guide/schedule",
        "kind": "issuer_exam_guide",
        "note": "보험개발원 공식 연간시험일정에는 2026년 시험만 기재되어 있으며, 확인한 일정표에 2027년 시험일은 없습니다. 2026년 시험일은 모두 지났습니다.",
        "status_label": "일정 공개 없음",
    })

# FSC published the full 2027 CPA plan on 2026-11-27, after the first audit.
SOURCE["NP:공인회계사"].update({
    "url": "https://www.fsc.go.kr/po040200/88258",
    "kind": "official_notice",
    "note": "금융위원회 공고 제2026-767호에 2027년 제62회 제1차, 제2차 시험일과 접수 기간이 발표되었습니다.",
    "status_label": "공식 일정 확인",
})

# The Q-Net 2027 professional pre-announcement postdates the first audit.
QNET_2027_NOTICE = (
    "https://www.q-net.or.kr/man004.do?ARTL_SEQ=5282729&BOARD_ID=Q001"
    "&gId=64&gSite=L&id=man00402"
)
for name in (
    "경매사", "경비지도사", "경영지도사", "관광통역안내사",
    "국가유산수리기술자", "기술지도사", "산업보건지도사", "산업안전지도사",
):
    SOURCE[f"NP:{name}"].update({
        "url": QNET_2027_NOTICE,
        "kind": "official_notice",
        "note": "Q-Net 2027년도 국가전문자격시험 시행일정 사전공고에 이 자격의 시험 날짜가 발표되어 저장했습니다. 최종 일정은 자격별 시행계획 공고에서 확인해 주세요.",
        "status_label": "공식 일정 확인",
    })
SOURCE["NP:국가유산수리기능자"].update({
    "url": QNET_2027_NOTICE,
    "kind": "official_notice",
    "note": "Q-Net 2027년도 사전공고에는 국가유산수리기능자 시행 기간이 회차별로 제시되었습니다. 24개 하위종목의 개별 응시일은 종목별 분산 시행으로 아직 확정해 표시할 수 없습니다.",
    "status_label": "시험 기간 확인",
})


# Provider-checked names from the older 35-name audit, with per-ID links and
# statuses. None of these notes claims that a new announcement is impossible.
for name in ("도선사", "산지경매사", "선박안전관리사", "선박조리사",
             "수면비행선박조종사", "운항사", "의료관리자", "전자기관사", "통신사"):
    put(name, "https://lems.seaman.or.kr/Lems/LAExamSchedule/selectLAExamScheduleView.do",
        "official_notice",
        "한국해양수산연수원의 확인한 2026 연간 일정표에서 이 종목의 남은 정확한 시험일을 확인하지 못했습니다. 2027 일정과 추가 회차는 공고 페이지에서 확인해 주세요.",
        "다음 시험일 미발표")

for name in ("건강운동관리사", "스포츠지도사"):
    put(name, "https://sqms.kspo.or.kr/info/schedPlan.kspo", "official_notice",
        "국민체육진흥공단의 확인한 2026 연간 자격검정 일정은 지났습니다. 2027 세부 종목과 등급별 정확한 시험일은 확인 시점에 발표되지 않았습니다.",
        "다음 시험일 미발표")

put("건축사", "https://www.kira.or.kr/jsp/main/01/01.jsp?ba_id=263386&mode=read",
    "official_notice", "대한건축사협회의 확인한 2026 공고에는 남은 시험일이 없습니다. 2027 예상 일정은 확정 공고가 아니므로 넣지 않았습니다.",
    "다음 시험일 미발표")
put("건축물에너지평가사", "https://min24.energy.or.kr/nbea/front/conts/103003000.do",
    "official_notice", "한국에너지공단의 2026 시험 일정은 10월 24일 2차 시험으로 끝났습니다. 12월 11일은 결과 발표일이며 시험일이 아닙니다. 2027 정확한 시험일은 확인되지 않았습니다.",
    "다음 시험일 미발표")
put("유통관리사", "https://license.korcham.net/co/examguide03.do?cd=0201&mm=31",
    "official_notice", "대한상공회의소의 확인한 2026 정기 검정은 끝났습니다. 2027 상시시험 시작 안내는 유통관리사 정기 검정일을 뜻하지 않으므로 적용하지 않았습니다.",
    "다음 시험일 미발표")
put("맞춤형화장품조제관리사", "https://license.korcham.net/co/examguide03.do?cd=0202&mm=34",
    "official_notice", "대한상공회의소의 2026 제11, 12회 시험은 5월 23일과 9월 19일로 지났습니다. 2027 정확한 시험일은 확인한 공식 일정표에 없습니다.",
    "다음 시험일 미발표")
put("스마트농업관리사", "https://www.koat.or.kr/board/notice/16270/view.do",
    "official_notice", "한국농업기술진흥원의 확인한 2026 시행계획은 시험 단계가 종료되었습니다. 이후 정확한 시험일 공고는 확인하지 못했습니다.",
    "다음 시험일 미발표")
put("치유농업사", "https://www.rda.go.kr/board/board.do?dataNo=100000813224&mode=view&prgId=nei_ancmttEntry",
    "official_notice", "농촌진흥청의 확인한 2026 시행계획은 시험 단계가 종료되었습니다. 결과 발표일을 시험일로 넣지 않았습니다. 이후 정확한 시험일 공고는 확인하지 못했습니다.",
    "다음 시험일 미발표")
put("나무의사", "https://namudr.kifds.or.kr/customer/notice/noticeDetail.do?boardId=240&noticeCheck=1&MENU_ID=G-01-00",
    "official_notice", "2027년 제13회 1차는 2월, 2차는 7월로 예고되었습니다. 사전 안내에는 정확한 시험일이 없으며 상세 시행계획은 기관 공지사항에서 확인해 주세요.",
    "시험 월만 발표")

PET = json.loads((ROOT / "audit_pet_behavior_cumulative_2026.json").read_text(encoding="utf-8"))
put("반려동물행동지도사", PET["source_url"], "official_notice",
    "농림축산식품부의 완료된 회차 누적 합격자 634명으로 1,000명 이하 제외 기준에 해당합니다. 2026 최종 결과가 나온 뒤 다시 확인해야 합니다. 2026 실기 일정의 개별 미래 날짜는 원문에서 확인되지 않았습니다.",
    "누적 취득 1,000명 이하")


# The official TS portal redirected the browser crawler, but its underlying
# issuer HWP/PDF files were fetched directly with ordinary HTTP requests.
AVIATION = json.loads((ROOT / "audit_kotsa_air_dec_2026.json").read_text(encoding="utf-8"))
AVIATION_FILE_BY_NAME = {
    "운송용조종사": "calendar", "사업용조종사": "calendar", "자가용조종사": "calendar",
    "경량항공기조종사": "light_aircraft", "항공정비사": "maintenance",
    "항공교통관제사": "air_traffic", "전문항공교통관제사": "air_traffic",
    "운항관리사": "flight_dispatch",
}
for name, slug in AVIATION_FILE_BY_NAME.items():
    qid = f"NP:{name}"
    rows = AVIATION["qualifications"][qid]
    put(name, AVIATION["source_files"][slug]["url"], "official_notice",
        f"한국교통안전공단의 2026 자격별 원문 일정표에서 11월 26일 이후 학과, 실기 {rows}건을 확인해 저장했습니다. 기종과 응시 형태에 따라 가능한 회차가 다르며 좌석과 변경 공고는 접수 화면에서 확인해야 합니다.",
        "공식 일정 확인")

TRAFFIC = json.loads((ROOT / "audit_kotsa_traffic_safety_dec_2026.json").read_text(encoding="utf-8"))
put("교통안전관리자", TRAFFIC["official_pdf"], "official_notice",
    "한국교통안전공단 2026 공식 계획의 12월 20~24일 시험을 장소별로 저장했습니다. 20일은 화성 미운영, 청주, 상주, 제주는 오후만 운영합니다. 접수는 잔여 좌석에 따릅니다.",
    "공식 일정 확인")

for name, menu in (("화물운송종사자격", "01050300"),
                   ("택시운전자격", "01050400"), ("버스운전자격", "01050200")):
    put(name, f"https://main.kotsa.or.kr/portal/contents.do?menuCode={menu}", "rolling_exam",
        "한국교통안전공단은 시험일과 접수를 TS 국가자격시험 예약 화면에서 확인하도록 안내합니다. 지점, 자격 종류, 잔여 좌석에 따라 선택 가능한 날이 달라 공개 연간 목록에서 개인의 다음 시험일을 확정할 수 없습니다.",
        "시험장 예약 확인")

for name in ("부조종사", "항공사", "항공기관사"):
    put(name, AVIATION["official_notice"], "issuer_exam_guide",
        "한국교통안전공단 2026 항공분야 공지는 자격 범위에 이 종목을 언급하지만 첨부된 자격별 일정표에서는 별도 적용 날짜를 확인하지 못했습니다. 다른 조종사, 정비사 시험일을 대신 표시하지 않았습니다.",
        "종목별 날짜 미확인")
put("초경량비행장치조종자", "https://main.kotsa.or.kr/portal/contents.do?menuCode=02020200",
    "issuer_exam_guide", "한국교통안전공단은 12개 기체 종류별 학과, 실기 시험을 운영하며 연간 공고 확인을 안내합니다. 확인한 공식 자료만으로 기체별 남은 정확한 날짜를 검증하지 못했습니다. 교관 양성교육 일정을 조종자 자격시험일로 넣지 않았습니다.",
    "기체별 일정 확인 필요")


def main() -> None:
    first_names = {f"NP:{r['name']}" for r in FIRST["qualifications"]}
    other_names = {f"NP:{name}" for group in OTHER["checked_missing_by_reason"] for name in group["names"]}
    expected = first_names | other_names
    if len(first_names) != 55 or len(other_names) != 35 or first_names & other_names:
        raise ValueError("Source audit scope changed")
    if set(SOURCE) != expected:
        raise ValueError(f"Source note coverage mismatch, missing={expected-set(SOURCE)}, extra={set(SOURCE)-expected}")
    with sqlite3.connect(DB) as connection:
        missing = [qid for qid in expected if not connection.execute("SELECT 1 FROM qualification WHERE id=?", (qid,)).fetchone()]
        if missing:
            raise ValueError(f"Qualification IDs missing from catalog: {missing}")
    output = {
        "checked_at_kst": datetime.now(ZoneInfo("Asia/Seoul")).isoformat(timespec="seconds"),
        "scope": "First 55 previously unchecked national-professional IDs plus 35 previously provider-checked IDs. Issuer source links and status notes, not a guarantee that all future notices have been found.",
        "counts": {"qualification_count": len(SOURCE),
                   "status_labels": dict(Counter(x["status_label"] for x in SOURCE.values())),
                   "kinds": dict(Counter(x["kind"] for x in SOURCE.values()))},
        "by_qualification": dict(sorted(SOURCE.items())),
    }
    DEST.write_text(json.dumps(output, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(output["counts"], ensure_ascii=False))


if __name__ == "__main__":
    main()
