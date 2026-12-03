"""Record exact official-page checks for the second half of missing NP names."""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo


ROOT = Path(__file__).resolve().parent
INPUT = ROOT / "audit_national_non_qnet_coverage_20261125.json"
OUTPUT = ROOT / "audit_national_second_half_sources_20261125.json"
DB = ROOT / "catalog.sqlite3"

# A check means the listed page was read. It is deliberately not a claim that
# every notice, subsidiary site, or later revision from that institution was
# exhausted.
CHECKED = {
    "수산물검사관": ("statutory_provider_selection_exam_no_future_day", "https://www.law.go.kr/lsLawLinkInfo.do?chrClsCd=010202&lsJoLnkSeq=1000478503", "The Agriculture and Fishery Products Quality Control Act article 91 requires an eligibility-based selection exam administered by the national inspection authority; no particular future day is published in this provision. It is distinct from 수산물품질관리사."),
    "아이돌봄사": ("training_and_screening_no_common_exam", "https://www.mogef.go.kr/nw/enw/nw_enw_s001d.do?bbtSn=713596&mid=mda700", "The ministry describes training plus background and health screening before certification; no shared nationwide examination day is specified."),
    "안마사": ("training_and_recognition_no_common_exam", "https://law.go.kr/lsLinkCommonInfo.do?chrClsCd=010202&lsJoLnkSeq=1025773703", "The current law sets visual impairment and designated education/training followed by provincial recognition; no common examination date is specified in this provision."),
    "장례지도사": ("training_and_review_no_common_exam", "https://www.law.go.kr/LSW/lsLawLinkInfo.do?chrClsCd=010202&lsJoLnkSeq=1000572164", "The current law specifies approved education and qualification review; this provision does not set a nationwide examination day."),
    "의료사회복지사": ("designated_training_no_separate_national_exam", "https://www.law.go.kr/lsLinkCommonInfo.do?chrClsCd=010202&lsJoLnkSeq=1029732611", "Social Welfare Services Act article 11(3) awards this specialization to a level-1 social worker after training at a designated institution; the level-1 exam is a distinct qualification and its day must not be copied here."),
    "학교사회복지사": ("designated_training_no_separate_national_exam", "https://www.law.go.kr/lsLinkCommonInfo.do?chrClsCd=010202&lsJoLnkSeq=1029732611", "Social Welfare Services Act article 11(3) awards this specialization to a level-1 social worker after training at a designated institution; the level-1 exam is a distinct qualification and its day must not be copied here."),
    "전문간호사": ("last_published_exam_past", "https://exam.koreanursing.or.kr/www/front/exam/schedule.do", "The official KNA schedule lists the 2026 first and second exams on July 5 and August 23, both past on 2026-11-25; no 2027 day was shown in the indexed official schedule. Direct page fetch timed out during this sweep."),
    "종자관리사": ("statutory_eligibility_and_continuing_education", "https://www.law.go.kr/LSW/lsLinkCommonInfo.do?lsJoLnkSeq=1021657079", "The regulation sets qualifying credentials and experience for registration; official 2026 seed-center notices are continuing education for already registered specialists, not a new qualification exam."),
    "직업능력개발훈련교사": ("training_and_credential_application_no_common_exam", "https://www.law.go.kr/LSW/lsLawLinkInfo.do?chrClsCd=010202&lsId=000117&lsJoLnkSeq=1000907327&print=print", "Article 33(2) describes qualifying through teacher training and other prescribed criteria, followed by certificate issuance; course assessments may have institution-specific days, not one national exam day."),
    "철도안전전문기술자": ("credential_routes_and_course_assessment_no_common_day", "https://kreta.kr/apply/qualify-standard.php", "The authorized railway-electric association describes experience-based routes and a test at the end of relevant training courses; these are field/provider-specific and this page does not publish one future day for every grade and field."),
    "철도운행안전관리자": ("recognized_training_no_common_exam", "https://law.go.kr/lsLinkCommonInfo.do?chrClsCd=010202&lspttninfSeq=64665", "Railway Safety Act enforcement decree article 60(1) requires completion of training at an approved institution; the checked legal provision does not set a national exam day."),
    "축산물품질평가사": ("statutory_provider_exam_no_public_future_day_verified", "https://www.law.go.kr/LSW/lsSideInfoP.do?docCls=jo&joBrNo=00&joNo=0037&lsiSeq=289591&urlMode=lsScJoRltInfoR", "Livestock Act article 37 requires an exam administered by the quality institute plus training. No future credential-exam date was verified on the institute pages checked; employee recruitment exam dates are distinct and were not copied."),
    "한약업사": ("province_announced_exam_no_national_day", "https://www.law.go.kr/LSW/lsInfoP.do?ancYnChk=0&efYd=20261112&lsiSeq=291819", "Pharmaceutical Affairs Act enforcement decree articles 25 and 28 place the written and practical exam with each province and require notice at least 30 days before its exam; no single national day is set here."),
    "행정사": ("last_published_exam_past", "https://www.q-net.or.kr/site/haengjung", "The official Q-Net qualification home shows the 2026 fourteenth exam notice; no 2027 fifteenth exam day was verified on that checked page."),
    "환경영향평가사": ("official_program_page_no_future_day", "https://keiti.re.kr/site/keiti/02/10202020000002018092810.jsp?tabNo=2", "The official KEITI program page describes the written/interview qualification exam and links the dedicated exam portal; it has no dated 2027 exam here, and the dedicated portal was unavailable to automated retrieval."),
    "환지사": ("statutory_exam_notice_no_future_day_verified", "https://www.law.go.kr/LSW/lsInfoP.do?ancYnChk=0&chrClsCd=010202&efYd=20260918&lsiSeq=288867", "The enforcement decree requires the minister to announce time and place 90 days before a farmland-readjustment professional exam. This legal page sets no upcoming exam date, and no ministry notice was verified in this sweep."),
    "위생사": ("last_published_exam_past", "https://www.kuksiwon.or.kr/subcnt/c_2021/1/view.do?itm_seq=21&seq=7", "The displayed exam was 2026-11-21; the 2027 exam date was not on this checked page."),
    "연구실안전관리사": ("last_published_exam_past", "https://www.msit.go.kr/bbs/view.do?bbsSeqNo=96&mId=310&mPid=121&nttSeqNo=3186641&sCode=user", "The ministry posted final 2026 results on 2026-11-09; no future exam date was verified from this notice."),
    "임상영양사": ("last_published_exam_past", "https://www.kidee2011.or.kr/board/uploaded/hz_board_notice/17691569161.pdf", "The official 2026 exam was 2026-04-26; no future date on this checked notice."),
    "한약조제사": ("future_date_not_announced_on_checked_page", "https://www.kuksiwon.or.kr/subcnt/c_2011/1/view.do?itm_seq=25&seq=7", "The official schedule says 추후공지 for the exam day, registration, and result."),
    "장제사": ("last_published_exam_past", "https://www.horsepia.com/hp/pa/hq/PAHQ2010/list.do", "The listed 2026 practical exam was 2026-10-23; no later exam on the checked list."),
    "재활승마지도사": ("last_published_exam_past", "https://www.horsepia.com/hp/pa/hq/PAHQ2010/list.do", "The listed 2026 practical period ended 2026-10-16; no later exam on the checked list."),
    "한국수어교원": ("prerequisite_exam_schedule_empty", "https://license.kpc.or.kr/nasec/qplus/main.do?qcertiCode=KSLT&qtype=qplus", "The separate Korean Sign Language teaching-ability test's official page says 시험일정 없음; teaching qualification also has other routes and credential review."),
    "자동차운전면허": ("center_and_candidate_booking", "https://www.safedriving.or.kr/drvLicnsExam/selectDrvLicnsExamSchedule.do?menuCd=MN-PO-1131", "Exam candidates select a center, vehicle class, and available date; no single national next day."),
    "자동차운전전문학원강사": ("official_overview_no_next_date", "https://www.safedriving.or.kr/itGuide/selectItGuide01.do", "Official overview says the annual exam schedule is announced early in the year; it does not provide a future day here."),
    "자동차운전전문학원기능검정원": ("official_overview_no_next_date", "https://www.safedriving.or.kr/itGuide/selectItGuide01.do", "Official overview says the annual exam schedule is announced early in the year; it does not provide a future day here."),
    "어린이집원장": ("credential_review_no_common_exam", "https://chrd.childcare.go.kr/ctis/content/cnt_intro_06.jsp", "The current official childcare qualification portal describes selecting the director certificate, submitting supporting documents, disqualification screening, and certificate issuance; it lists no common exam date."),
    "정신건강간호사": ("training_and_application_no_common_exam", "https://www.ncmh.go.kr/ncmh/board/openDataPoplView.do?board_id=ncmh_OPEN_BOARD_DATA&menu_cd=07_02&no=166", "Official 1/2-grade professional certificate is based on designated training or qualifying experience, then application."),
    "정신건강사회복지사": ("training_and_application_no_common_exam", "https://www.ncmh.go.kr/ncmh/board/openDataPoplView.do?board_id=ncmh_OPEN_BOARD_DATA&menu_cd=07_02&no=166", "Official 1/2-grade professional certificate is based on designated training or qualifying experience, then application."),
    "정신건강임상심리사": ("training_and_application_no_common_exam", "https://www.ncmh.go.kr/ncmh/board/openDataPoplView.do?board_id=ncmh_OPEN_BOARD_DATA&menu_cd=07_02&no=166", "Official 1/2-grade professional certificate is based on designated training or qualifying experience, then application."),
    "정신건강작업치료사": ("training_and_application_no_common_exam", "https://www.ncmh.go.kr/ncmh/board/openDataPoplView.do?board_id=ncmh_OPEN_BOARD_DATA&menu_cd=07_02&no=166", "Official 1/2-grade professional certificate is based on designated training or qualifying experience, then application."),
    "평생교육사": ("institutional_application_no_common_exam", "https://lledu.nile.or.kr/issue/application/", "The official certificate application goes through the completing institution and includes practical training documents; no shared exam day."),
    "진술조력인": ("training_selection_not_common_exam", "https://moj.go.kr/bbs/moj/184/603872/artclView.do", "The 2026 official notice concerns selecting candidates for training, not an open recurring credential exam."),
    "한국어교원": ("separate_prerequisite_exam_past", "https://www.q-net.or.kr/rcv003.do?gId=36&gSite=L&id=rcv00305", "One path uses the distinct Korean teaching-ability test; its 2026 written/interview days are past. Do not copy those dates to the teaching certificate."),
    "주택관리사": ("distinct_exam_qualification", "https://www.q-net.or.kr/anc001.do?gId=59&gSite=L&id=anc00101", "The Q-Net exam is for 주택관리사보, a distinct catalog entry; no 2027 day was verified and its old days were not copied."),
    "화재조사관": ("last_published_exam_past", "https://www.nfsa.go.kr/nfa/news/notice/", "The fire agency posted the 21st exam final results on 2026-10-21; no later exam date verified from the checked notices."),
    "아마추어무선기사": ("provider_overview_no_next_day", "https://www.cq.or.kr/qh_quagm02_003.do", "The official overview describes periodic/on-demand professional qualification testing; no individual future day on this checked page."),
}

# The military certificates are administered inside the armed forces. Their
# official subject/method documents should not be misread as public exam dates.
for _name in (
    "수중무인기조작사", "수중발파사", "심해잠수사", "영상판독사", "탄약안전관리사",
    "폭발물처리사", "함정손상통제사", "항공장구관리사", "헬기정비사",
):
    CHECKED[_name] = (
        "official_military_method_no_public_future_day",
        "https://www.law.go.kr/LSW/lsInfoR.do?ancYnChk=0&chrClsCd=010202&efYd=20260804&lsiSeq=288529",
        "The current Military Personnel Management Act regulations list national-defense qualifications, grades, test units, and eligibility; they do not publish a public future exam day for this specific qualification.",
    )

# Teacher licenses have several award routes, including document review and
# in some cases an exam. Do not assert that no exam can exist.
for _name in ("실기교사", "영양교사", "전문상담교사", "정교사", "준교사"):
    CHECKED[_name] = (
        "official_teacher_license_framework_no_future_day",
        "https://www.law.go.kr/lsLinkCommonInfo.do?chrClsCd=010202&lsJoLnkSeq=1027305327",
        "The teacher-license examination regulation covers document-based and examination routes; this provision supplies no published future exam day for this license class.",
    )


def main() -> None:
    original = json.loads(INPUT.read_text(encoding="utf-8"))
    names = original["not_individually_verified_missing_names"][55:110]
    if len(names) != 55:
        raise ValueError("Expected exactly 55 second-half names")
    with sqlite3.connect(DB) as connection:
        saved = {
            row[0]: row[1] for row in connection.execute(
                "SELECT q.name, COUNT(*) FROM qualification q JOIN exam_event e ON e.qualification_id=q.id "
                "WHERE q.family='national_professional' AND e.exam_end>=? GROUP BY q.name",
                ("2026-11-25",),
            )
        }
    rows = []
    for name in names:
        if name in saved:
            item = {"name": name, "status": "saved_future_or_ongoing_event", "saved_events": saved[name]}
        elif name in CHECKED:
            status, url, finding = CHECKED[name]
            item = {"name": name, "status": status, "checked_official_url": url, "finding_on_checked_page": finding}
        else:
            item = {"name": name, "status": "not_individually_verified_in_this_sweep"}
        rows.append(item)
    report = {
        "checked_at_kst": datetime.now(ZoneInfo("Asia/Seoul")).isoformat(timespec="seconds"),
        "scope": "Names 56-110 in original national non-Q-Net missing-name list; official pages only",
        "counts": {"scope": len(rows),
                   "with_saved_future_or_ongoing_exam": sum(r["status"] == "saved_future_or_ongoing_event" for r in rows),
                   "checked_official_page_without_saved_future_day": sum(r["status"] not in ("saved_future_or_ongoing_event", "not_individually_verified_in_this_sweep") for r in rows),
                   "still_not_individually_verified": sum(r["status"] == "not_individually_verified_in_this_sweep" for r in rows)},
        "qualifications": rows,
        "limitation": "A checked official page or legal provision without a future day is not proof no future date is published elsewhere or will be published later. Source snapshots for imported events have a separate audit. Military and teacher credentials may use unit, course, route, or region-specific assessments; dates were not inferred from unrelated exams.",
    }
    OUTPUT.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report["counts"], ensure_ascii=False))


if __name__ == "__main__":
    main()
