"""Document the official-source sweep for the first 55 previously unchecked NP titles.

This is an audit of pages checked on 2026-11-25, not proof that a future
announcement cannot exist elsewhere or be published after the check.
"""

from __future__ import annotations

import json
import sqlite3
from collections import Counter
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo


ROOT = Path(__file__).resolve().parent
DB = ROOT / "catalog.sqlite3"
PRIOR = ROOT / "audit_national_non_qnet_coverage_20261125.json"
DEST = ROOT / "audit_national_first55_20261125.json"
CHECK_DATE = "2026-11-25"
records: dict[str, dict] = {}


def put(status: str, name: str, url: str, finding: str, evidence: str = "official_page") -> None:
    if name in records:
        raise ValueError(f"Duplicate audit item: {name}")
    records[name] = {"status": status, "official_url": url, "finding": finding,
                     "evidence": evidence}


# Exact future days, raw originals and import validation are in these reports.
for name, report in (
    ("동력수상레저기구조종면허", "audit_kcg_boat_license_dec_2026.json"),
    ("마리나선박정비사", "audit_marina_mechanic_dec_2026.json"),
    ("방재전문인력", "audit_bcdm_disaster_expert_2026_66.json"),
    ("소방안전관리자", "audit_kfsi_fire_safety_late_2026.json"),
):
    source = json.loads((ROOT / report).read_text(encoding="utf-8"))
    url = (source.get("official_pdf") or source.get("official_notice") or source.get("source_url") or
           source.get("homepage"))
    if not url:
        raise ValueError(f"Missing issuer URL in {report}")
    put("published_future_imported", name, url, f"검증된 미래 시험일을 DB에 반영함. 원문/행별 근거: {report}", report)

put("excluded_cumulative_at_or_below_1000", "말조련사",
    "https://horsepia.com/hp/pa/hq/HQ0010C_001_001_001.do",
    "2012~2025년 공식 누적 취득자 758명. 사용자의 1,000명 이하 제외 기준 적용. 2026 실적 공개 후 재확인 필요.",
    "audit_horsepia_cumulative_2025.json")


# The checked current official annual notices contain only past exam days.
for name, url, finding in [
    ("가축인공수정사", "https://www.rda.go.kr/board/board.do?dataNo=100000809650&mode=view&prgId=nei_ancmttEntry", "농촌진흥청 2026 필기 7/11, 실기 8/29 공고. 2027 정확한 시험일은 확인한 공고에 없음."),
    ("간호조무사", "https://www.kuksiwon.or.kr/subcnt/c_2028/1/view.do?itm_seq=28&seq=7", "국시원 2026 3월·9월 시험은 지남. 확인한 2027 요양보호사 공고를 간호조무사 일정으로 혼용하지 않음."),
    ("경매사", "https://www.q-net.or.kr/site/kyungmae", "Q-Net의 확인한 2026 경매사 일정은 모두 지남. 2027 정확한 날짜 공고 미확인."),
    ("경비지도사", "https://www.q-net.or.kr/site/security", "Q-Net 2026 시험은 11/21까지로 지남. 2027 정확한 날짜 공고 미확인."),
    ("경영지도사", "https://www.q-net.or.kr/site/MC", "Q-Net의 확인한 2026 일정은 모두 지남. 2027 정확한 날짜 공고 미확인."),
    ("경주선수", "https://www.kcycle.or.kr/customerplaza/notice/26113", "국민체육진흥공단 공식 이미지의 2026 자격검정은 11/18에 시행되어 지남. 모집과 자격검정의 날짜를 혼용하지 않음. 원문 이미지: raw/kcycle_racer_qualification_2026_notice.png."),
    ("공인회계사", "https://www.fsc.go.kr/no010104/87472?curPage=1", "금융위원회 2027 제62회 서류접수 공고는 시험일 공고가 아님. 2026-09 보도자료는 2027 시행계획을 11월에 공고할 예정이라고만 알림. 확인 시점 정확한 시험일 미확인."),
    ("관광통역안내사", "https://www.q-net.or.kr/site/interpreter", "Q-Net의 확인한 2026 일정은 11/14까지로 지남. 2027 정확한 날짜 공고 미확인."),
    ("국가유산수리기능자", "https://www.q-net.or.kr/man001.do?gSite=L&gId=43", "Q-Net의 확인한 2026 기능자 검정은 지남. 2027 정확한 날짜 공고 미확인."),
    ("국가유산수리기술자", "https://www.q-net.or.kr/man001.do?gSite=L&gId=42", "Q-Net의 확인한 2026 기술자 검정은 지남. 기능자와 혼동하지 않음. 2027 정확한 날짜 공고 미확인."),
    ("기록물관리전문요원", "https://www.archives.go.kr/next/newrecordsMngPro/recordsMngProInfo.do", "국가기록원 2026 시험 4/25 및 결과 공고 확인. 2027 정확한 시험일 미확인."),
    ("기술지도사", "https://www.q-net.or.kr/site/TC", "Q-Net의 확인한 2026 일정은 지남. 2027 정확한 날짜 공고 미확인."),
    ("기업재난관리사", "https://www.bcdm.or.kr/examinfo/announce.asp?Ls_Mode=view&Ls_Page=1&Ls_UniqNum=20261021124752", "확인한 마지막 기업재난관리사 2026 공고는 11/21로 지남. 같은 사이트의 12/5 방재전문인력 공고는 별도 자격임. 2027 변경 안내에 정확한 시험일 없음."),
    ("무대예술전문인", "https://www.ntok.go.kr/staff/examguide/examschedule", "2026 공식 시행공고의 필기와 실기 시험일은 지남. 2027 정확한 날짜 공고 미확인."),
    ("무선통신사", "https://www.cq.or.kr/qh_quagm03_001.do", "한국방송통신전파진흥원 2026 연간 전문자격 일정의 무선통신사 마지막 회차는 11월, 12월 일정 없음. 2027 정확한 날짜 공고 미확인."),
    ("박물관·미술관학예사", "https://www.q-net.or.kr/site/curator", "Q-Net의 2026 준학예사 11/14 시험은 지남. 준학예사 시험을 학예사 전체 등급에 적용하지 않음. 2027 정확한 날짜 공고 미확인."),
    ("법무사", "https://exam.scourt.go.kr/", "법원 시험포털 진입 페이지는 확인했으나 2027 상세 시행계획 문서가 확인되지 않음. 2026 1·2차 시행일은 지남. 포털 상세 접근 한계 있음."),
    ("보세사", "https://www.customs.go.kr/kcs/na/ntt/selectNttInfo.do?bbsId=1364&mi=2895&nttSn=10159866&nttSnUrl=74f6f6742f6801c26f4e542e63ee976a", "관세청 2026 보세사 시험은 7/4로 지남. 2027 정확한 날짜 공고 미확인."),
    ("산업보건지도사", "https://www.q-net.or.kr/site/indusani", "Q-Net의 확인한 2026 산업보건지도사 일정은 지남. 산업안전지도사와 혼용하지 않음. 2027 정확한 날짜 공고 미확인."),
    ("산업안전지도사", "https://www.q-net.or.kr/site/indusafe", "Q-Net의 확인한 2026 산업안전지도사 일정은 지남. 2027 정확한 날짜 공고 미확인."),
]:
    put("checked_2026_notice_past_no_future_exact_day_found", name, url, finding)


# Some qualifications are awarded through required education, prior licences or
# individual provider assessment. A training date must not become an exam date.
for name, url, finding in [
    ("고속구조정조종사", "https://www.law.go.kr/LSW/LsiJoLinkP.do?lsNm=%EC%84%A0%EC%9B%90%EB%B2%95+%EC%8B%9C%ED%96%89%EA%B7%9C%EC%B9%99&paras=1", "선원법 시행규칙 제43조의2의 선행 구명정 자격 및 지정 교육 이수 후 발급. 공개 전국 단일 시험일 없음."),
    ("구명정조종사", "https://www.law.go.kr/LSW/LsiJoLinkP.do?lsNm=%EC%84%A0%EC%9B%90%EB%B2%95+%EC%8B%9C%ED%96%89%EA%B7%9C%EC%B9%99&paras=1", "선원법 시행규칙 제43조의 구명정 자격·교육 경로. 해기사 시험 일정과 별개."),
    ("국외여행인솔자", "https://tchrm.or.kr/certificate/info/procedure", "자격 인정교육/소양교육의 지정기관별 이수와 발급 경로. 하나의 전국 검정일로 표현할 수 없음."),
    ("기상면허", "https://www.kmiti.or.kr/kr/contents/busi_04_02/view.do", "관련 자격·경력 및 면허취득 교육을 통한 발급 경로. 교육일을 개방형 면허시험일로 기록하지 않음."),
    ("기술거래사", "https://www.kiat.or.kr/front/board/boardContentsView.do?board_id=90&contents_id=cf53d83a4abc4abeb9c48d9fe2304793", "한국산업기술진흥원 2026 등록·교육·평가 절차 공고. 단일 공개 시험일로 단정하지 않음."),
    ("데이터거래사", "https://datatrade.kodia.kr/board/boardDetail.do?boardTy=1&no=BOD_00000895", "데이터거래사 공식 공고는 교육 접수 일정. 교육 일정과 자격 검정일을 혼동하지 않음."),
    ("도시농업관리사", "https://law.go.kr/lsLinkCommonInfo.do?chrClsCd=010202&lsJoLnkSeq=1004170073", "도시농업 관련 국가기술자격과 지정 전문교육 이수 후 발급. 자체 독립 시험일 없음."),
    ("목구조기술자", "https://winz.forest.go.kr/usr/edu/tem/selectTmbrEdctnWstexIntrdView.do", "산림청 목재정보서비스의 교육·자격요건 경로. 교육기관별 과정이지 단일 공개 전국 검정일 아님."),
    ("목재등급평가사", "https://winz.forest.go.kr/usr/edu/tem/selectTmbrEdctnGradEvltnIntrdView.do", "산림청 목재정보서비스는 양성교육과 자격기준 충족 후 등록이라고 설명. 2026 양성교육 모집일을 시험일로 입력하지 않음."),
    ("문화예술교육사", "https://www.law.go.kr/flDownload.do?bylClsCd=110201&flSeq=158241831&gubun=", "문화예술교육 지원법상 학력·경력 및 교육과정 이수 요건으로 자격 심사. 발급신청일과 시험일은 다름."),
    ("보건교사", "https://law.go.kr/lsLinkCommonInfo.do?chrClsCd=010202&lsJoLnkSeq=1017011299", "교원자격증 취득 경로. 공립학교 임용시험은 이미 자격증을 가진 사람의 채용시험이라 자격 취득일로 넣지 않음."),
    ("보육교사", "https://chrd.childcare.go.kr/ctis/content/tch_kind_01_0.jsp", "자격기준·교과목 이수 및 서류 심사 후 자격증 발급. 별도 전국 자격시험일 없음."),
    ("사서", "https://www.gov.kr/mw/AA020InfoCappView.do?CappBizCD=13700000124&tp_seq=", "정부24 안내는 1급정사서·2급정사서·준사서 자격 기준 충족자의 발급 신청. 사서직 채용일과 혼용하지 않음."),
    ("사서교사", "https://law.go.kr/lsLinkCommonInfo.do?chrClsCd=010202&lsJoLnkSeq=1017011299", "교원자격증 취득 경로. 임용시험은 자격 취득을 위한 별도 검정일이 아님."),
    ("산림교육전문가", "https://license.fowi.or.kr/licenseEdu/LicenseEduInfo.do", "산림교육전문가 양성과정 이수 및 발급 경로. 교육기관별 일정과 전국 자격시험을 구분."),
    ("산림기술자", "https://ftims.forest.go.kr/FTIMS/htmlView.do?htmlUrl=HTML%2Feng%2FEngInfomation01&menuNo=2200100100", "산림기술정보통합관리시스템의 기존 자격·경력·교육 요건에 따른 자격 관리/발급. 별도 단일 시험일 아님."),
    ("산림레포츠지도사", "https://fotilms.forest.go.kr/prtcpnt/board/commonBoardDataView.do?bbs_code=1&ntt_sn=1408", "산림교육원 자격증 발급·교육과정 안내. 교육과정 날짜를 자격시험일로 입력하지 않음."),
    ("수목치료기술자", "https://namudr.kifds.or.kr/intro/ExamIntro02.do?MENU_ID=A-02-00", "양성기관에서 190시간 교육 후 기관 자체시험 합격. 기관별 자체시험일을 전국 단일 시험일로 합치지 않음."),
]:
    put("training_issuance_or_provider_assessment_no_single_public_day", name, url, finding)


for name in (
    "국방무인기조종사", "국방보안관리사", "국방사업관리사",
    "군항공교통관제사", "군항공기사고구조사", "낙하산전문포장사", "방호기술관리사",
):
    put("military_qualification_no_public_exact_day_verified", name,
        "https://www.law.go.kr/법령/군인사법시행규칙/제83조의3",
        "군인사법 시행규칙 제83조의3에 등재된 국방자격. 검정실시부대/응시자격은 법령에서 확인했으나 해당 종목의 공개된 2026-11-25 이후 정확한 검정일은 확인하지 못함.")

put("provider_registration_exam_no_public_future_day_verified", "경주심판",
    "https://www.kboat.or.kr/customerplaza/faq",
    "공단 공식 FAQ는 3~6개월 심판교육 후 등록시험이라고 설명. 다음 모집/등록시험 정확한 날짜는 확인한 공식 공고에 없음.")
put("official_exam_day_not_found", "농산물검사관",
    "https://www.naqs.go.kr/hp/contents/contentsTab.do?menuId=MN20390",
    "농관원 공식 업무목록은 검사관 자격시험 및 발급을 확인하지만 2026-11-25 이후 정확한 시행일 공고는 확인되지 않음. 농산물품질관리사(Q-Net)와 별도 종목.")

for name in ("보험계리사", "보험중개사", "손해사정사"):
    put("issuer_exam_portal_inaccessible_future_day_unverified", name,
        "https://www.insis.or.kr:8443/",
        "보험개발원 보험전문인시험 포털 HTTPS 8443 접속이 확인 시점에 시간 초과. 2027 공식 시행계획의 정확한 날짜를 검증하지 못함. 미공개로 단정하지 않음.",
        "connection_timeout_2026-11-25")


def main() -> None:
    prior_names = json.loads(PRIOR.read_text(encoding="utf-8"))["not_individually_verified_missing_names"][:55]
    if len(prior_names) != 55 or set(records) != set(prior_names):
        missing = set(prior_names) - set(records)
        extra = set(records) - set(prior_names)
        raise ValueError(f"Audit coverage mismatch, missing={missing}, extra={extra}")
    with sqlite3.connect(DB) as connection:
        by_qid = dict(connection.execute(
            "SELECT qualification_id,count(*) FROM exam_event "
            "WHERE exam_end >= ? AND qualification_id IN (?,?,?,?) "
            "GROUP BY qualification_id",
            (CHECK_DATE, "NP:동력수상레저기구조종면허", "NP:마리나선박정비사",
             "NP:방재전문인력", "NP:소방안전관리자"),
        ).fetchall())
        all_rows = []
        for number, name in enumerate(prior_names, 1):
            item = {"index": number, "qualification_id": f"NP:{name}", "name": name,
                    **records[name]}
            if item["status"] == "published_future_imported":
                item["future_or_ongoing_event_rows_in_db"] = by_qid.get(f"NP:{name}", 0)
                if item["future_or_ongoing_event_rows_in_db"] == 0:
                    raise ValueError(f"Imported row disappeared: {name}")
            all_rows.append(item)
    output = {
        "checked_at_kst": datetime.now(ZoneInfo("Asia/Seoul")).isoformat(timespec="seconds"),
        "scope": "First 55 names in prior audit's not_individually_verified_missing_names only. Official issuer/law/calendar pages checked. Later or non-indexed announcements may exist.",
        "date_cutoff": CHECK_DATE,
        "counts": {"names_in_scope": len(all_rows),
                   "checked_names": len(all_rows),
                   "future_date_qualification_count": sum(x["status"] == "published_future_imported" for x in all_rows),
                   "future_or_ongoing_event_rows_in_db": sum(x.get("future_or_ongoing_event_rows_in_db", 0) for x in all_rows),
                   "excluded_below_cumulative_threshold": sum(x["status"].startswith("excluded_") for x in all_rows),
                   "without_verified_future_day_and_not_excluded": sum(not x["status"].startswith(("published_", "excluded_")) for x in all_rows),
                   "status_counts": dict(Counter(x["status"] for x in all_rows))},
        "qualifications": all_rows,
        "caveat": "A searched page without a future day is not proof that no future exam is scheduled. Grade, provider, venue, eligibility and announcement changes require live recheck. Education or issuance dates are not represented as exam events.",
    }
    DEST.write_text(json.dumps(output, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(output["counts"], ensure_ascii=False))


if __name__ == "__main__":
    main()
