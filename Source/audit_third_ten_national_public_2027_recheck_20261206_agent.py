"""Read-only check of ten more national/public qualification schedule gaps.

This script snapshots official pages and records the precise limits of each check.
It deliberately does not create dates from a previous year's exam, a 2027
training plan, a question-setting plan, or an inaccessible JavaScript portal.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
from xml.etree import ElementTree

import requests
from bs4 import BeautifulSoup


ROOT = Path(__file__).resolve().parent
AUDIT = ROOT / "audit_third_ten_national_public_2027_recheck_20261206_agent.json"
RAW_DIR = ROOT / "raw" / "third_ten_national_public_2027_recheck_20261206_agent"
SOURCES = {
    "kspo_health_schedule": "https://sqms.kspo.or.kr/info/schedPlan.kspo?QF_GRADE_CD=HEXM",
    "kspo_sports_grade_schedule": "https://sqms.kspo.or.kr/info/schedPlan.kspo?QF_GRADE_CD=LSC2",
    "kspo_notice_list": "https://sqms.kspo.or.kr/info/noticeList.kspo",
    "kea_building_energy_schedule": "https://min24.energy.or.kr/nbea/front/conts/103003000.do",
    "kpc_lab_safety": "https://license.kpc.or.kr/nasec/qplus/main.do?qcertiCode=LSM&qtype=qplus",
    "kpc_smart_farming": "https://license.kpc.or.kr/nasec/qplus/main.do?qcertiCode=SFM&qtype=qplus",
    "kpc_sign_language": "https://license.kpc.or.kr/nasec/qplus/main.do?qcertiCode=KSLT&qtype=qplus",
    "msit_lab_2027_training_only": "https://www.msit.go.kr/bbs/view.do?bbsSeqNo=96&mId=310&mPid=121&nttSeqNo=3186642&sCode=user",
    "mafra_smart_first_57_acquirers": "https://www.mafra.go.kr/bbs/home/792/594067/download.do",
    "keiti_environmental_assessor": "https://www.keiti.re.kr/site/keiti/02/10202020000002018092810.jsp",
    "keiti_2026_assessor_plan": "https://www.keiti.re.kr/site/keiti/ex/board/View.do?bcIdx=39497&cbIdx=277",
    "ecosq_schedule_portal": "https://ecosq.or.kr/websquare.do",
    "ts_drone_exam_overview": "https://main.kotsa.or.kr/portal/contents.do?menuCode=02020200",
    "ts_exam_schedule_portal": "https://lic2.kotsa.or.kr/",
    "incheon_ged_notice_list": "https://ice.go.kr/ice/na/ntt/selectNttList.do?bbsId=1776&mi=10988",
    "incheon_ged_2027_question_plan": "https://www.ice.go.kr/ice/na/ntt/selectNttInfo.do?bbsAllTy=exam&bbsAllView=Y&mi=12237&nttSn=3386088",
    "gyeonggi_ged_middle_info": "https://www.goe.go.kr/goe/cm/cntnts/cntntsView.do?cntntsId=1061&mi=10523",
    "social_worker_law_article_11": "https://www.law.go.kr/lsLinkCommonInfo.do?chrClsCd=010202&lsJoLnkSeq=1029732611",
    "medical_social_worker_guideline": "https://img.kamsw.or.kr/outpage/img/%EC%98%81%EC%97%AD%EB%B3%84%EC%9D%98%EB%A3%8C%EC%82%AC%ED%9A%8C%EB%B3%B5%EC%A7%80%EC%82%AC_%EC%9E%90%EA%B2%A9%EA%B4%80%EB%A6%AC%EC%A7%80%EC%B9%A8.pdf",
}
TARGETS = (
    ("NP:건강운동관리사", "kspo_health_schedule", "checked_no_published_2027_exam_date",
     "국민체육진흥공단의 해당 자격 연간계획은 2026년 필기·실기·구술 일정만 표시하며 2027 회차는 표시하지 않는다."),
    ("NP:스포츠지도사", "kspo_sports_grade_schedule", "checked_no_published_2027_exam_date",
     "국민체육진흥공단의 2급 생활스포츠지도사 및 공지 목록은 2026년 계획이다. 포괄 자격에는 전문/생활, 등급, 종목별 실기 단계가 있으므로 한 등급의 날짜를 전체 자격으로 복사하지 않는다."),
    ("NP:건축물에너지평가사", "kea_building_energy_schedule", "checked_no_published_2027_exam_date",
     "한국에너지공단의 현재 공식 시험일정 표는 제12회 2026년 계획까지다. 2026년 12월 11일은 이미 치른 2차 시험의 합격 발표일이다."),
    ("NP:연구실안전관리사", "kpc_lab_safety", "checked_no_published_2027_exam_date",
     "한국생산성본부 자격시험 화면은 '시험일정 없음'을 표시한다. 2027년 교육·훈련 시행계획은 이미 취득한 연구실안전관리사를 위한 교육이며 자격시험이 아니다."),
    ("NP:스마트농업관리사", "kpc_smart_farming", "checked_no_published_2027_exam_date",
     "한국생산성본부 공식 화면은 '시험일정 없음'과 2026년 제2회 발표 공지만 표시한다. 누적 고유 취득자 1,000명 초과는 아직 입증하지 못했다."),
    ("NP:한국수어교원", "kpc_sign_language", "checked_no_published_2027_exam_date",
     "한국수어교육능력검정시험 화면은 '시험일정 없음'과 2026년 제8회까지만 표시한다. 이는 한국수어교원 2급 취득 경로 중 하나이고, 1·2급 포괄 자격에 날짜를 그대로 연결하지 않는다."),
    ("NP:환경영향평가사", "keiti_environmental_assessor", "schedule_portal_access_limited",
     "한국환경산업기술원은 이 시험의 필기·면접 시행을 확인하지만 날짜는 에코스퀘어로 연결한다. 에코스퀘어는 JavaScript 초기 화면만 수집돼 현재 2027 공고의 유무를 확정할 수 없다."),
    ("NP:초경량비행장치조종자", "ts_drone_exam_overview", "schedule_portal_access_limited",
     "한국교통안전공단은 학과·실기와 12개 자격종류를 명시하고 연간일정을 별도 TS 국가자격시험 사이트로 안내한다. 일정 포털 원문에 접근하지 못해 2027 날짜의 유무를 확정할 수 없다."),
    ("PUBLIC:ged-middle", "incheon_ged_notice_list", "checked_no_published_2027_exam_date",
     "인천교육청 검정고시 공고 첫 페이지의 2027 자료는 초·중·고 출제 계획이다. 시행계획 공고는 2026년 제2회까지만 보이며, 경기도교육청의 '4월초~중순'은 일반적인 시기 안내라 정확한 날짜가 아니다."),
    ("NP:의료사회복지사", "social_worker_law_article_11", "no_common_exam_training_based",
     "의료사회복지사는 1급 사회복지사 자격 후 지정 수련기관의 수련을 거쳐 부여하는 영역별 자격이다. 별도의 전국 공통 의료사회복지사 자격시험일을 만들 수 없다."),
)


def snapshot(pair: tuple[str, str]) -> dict:
    name, url = pair
    try:
        response = requests.get(url, timeout=25)
        raw = response.content
        RAW_DIR.mkdir(parents=True, exist_ok=True)
        suffix = ".pdf" if raw.startswith(b"%PDF") else ".html"
        path = RAW_DIR / f"{name}{suffix}"
        path.write_bytes(raw)
        content = "" if suffix == ".pdf" else " ".join(
            BeautifulSoup(response.text, "html.parser").stripped_strings
        )
        access = "retrieved"
        if any(x in content[:1500] for x in ("방문자 확인", "Access Denied", "Web Page Blocked", "자동등록방지를 위해", "비정상 접근으로 인하여")):
            access = "blocked"
        elif response.status_code >= 400:
            access = "http_error"
        elif name in {"ecosq_schedule_portal", "ts_exam_schedule_portal"} and len(content) < 500:
            access = "javascript_shell"
        return {
            "name": name, "url": url, "raw_path": path.relative_to(ROOT).as_posix(),
            "sha256": hashlib.sha256(raw).hexdigest(), "bytes": len(raw),
            "http_status": response.status_code, "access": access,
            "contains_2027_text_anywhere": "2027" in content,
            "contains_exam_schedule_none": "시험일정 없음" in content,
        }
    except requests.RequestException as exc:
        return {"name": name, "url": url, "access": "fetch_error", "error": str(exc)}


def qualification_row(db: sqlite3.Connection, identifier: str) -> dict:
    row = db.execute(
        "SELECT q.name,q.grade,q.family,q.managing_body,COUNT(e.id),"
        "SUM(CASE WHEN COALESCE(e.exam_end,e.exam_start)>='2026-12-06' THEN 1 ELSE 0 END) "
        "FROM qualification q LEFT JOIN exam_event e ON e.qualification_id=q.id "
        "WHERE q.id=? GROUP BY q.id", (identifier,)
    ).fetchone()
    assert row is not None, identifier
    assert row[5] == 0, f"future exam event already saved for {identifier}"
    return {"qualification_id": identifier, "name": row[0], "grade": row[1],
            "family": row[2], "managing_body": row[3],
            "saved_events": row[4], "future_or_ongoing_event_windows": row[5]}


def capture() -> None:
    with ThreadPoolExecutor(max_workers=5) as pool:
        snapshots = list(pool.map(snapshot, SOURCES.items()))
    with sqlite3.connect(f"file:{ROOT / 'catalog.sqlite3'}?mode=ro", uri=True) as db:
        rows = []
        for identifier, source, status, note in TARGETS:
            row = qualification_row(db, identifier)
            row.update({"main_source_snapshot": source,
                        "2027_exam_date_status": status, "evidence_and_scope": note,
                        "cumulative_unique_acquirer_threshold": "not_required_for_no_import; unverified unless separately documented"})
            rows.append(row)
        wrong_qnet_identity = db.execute(
            "SELECT qnet_code,qualification_id,qnet_name FROM qnet_catalog_map WHERE qnet_code='9696'"
        ).fetchone()
        assert wrong_qnet_identity == ("9696", "QN:S:9696", "경매사(청과)")
    old_note = json.loads((ROOT / "national_secondhalf_display_notes_20261125.json").read_text(encoding="utf-8"))[
        "by_qualification"
    ]["NP:환경영향평가사"]
    catalog_raw = ROOT / "raw" / "qnet_catalog.xml"
    qnet_schedule_raw = ROOT / "raw" / "qnet_schedule_xml_2026" / "9696.xml"
    keiti_attachment_raw = RAW_DIR / "keiti_2026_assessor_plan_attachment.hwp"
    catalog_match = [
        (item.findtext("jmcd"), item.findtext("jmfldnm"))
        for item in ElementTree.fromstring(catalog_raw.read_bytes()).findall(".//item")
        if item.findtext("jmcd") == "9696"
    ]
    assert catalog_match == [("9696", "경매사(청과)")]
    qnet_schedule_match = [
        (item.findtext("implplannm"), item.findtext("jmfldnm"))
        for item in ElementTree.fromstring(qnet_schedule_raw.read_bytes()).findall(".//item")
    ]
    assert qnet_schedule_match == [("2026년 제 24회 경매사", "경매사(청과)")]
    assert keiti_attachment_raw.read_bytes().startswith(bytes.fromhex("d0cf11e0a1b11ae1"))
    supporting_official_raw = []
    for name, path, url, observed in (
        ("qnet_national_qualification_catalog", catalog_raw,
         "http://openapi.q-net.or.kr/api/service/rest/InquiryListNationalQualifcationSVC/getList",
         "Catalog item jmcd=9696, jmfldnm=경매사(청과)"),
        ("qnet_9696_2026_schedule", qnet_schedule_raw,
         "http://openapi.q-net.or.kr/api/service/rest/InquiryTestInformationNTQSVC/getJMList?jmCd=9696",
         "Schedule item implplannm=2026년 제 24회 경매사, jmfldnm=경매사(청과)"),
        ("keiti_2026_assessor_plan_attachment", keiti_attachment_raw,
         "https://www.keiti.re.kr/common/board/Download.do?bcIdx=39497&cbIdx=277&fileNo=1&streFileNm=c51e55ba-275b-4112-937d-452cc5648817",
         "Official HWP title: 한국환경산업기술원 공고 제2025-151호; 제27회 및 제28회 환경영향평가사 국가자격시험 시행계획"),
    ):
        raw = path.read_bytes()
        supporting_official_raw.append({"name": name, "url": url,
            "raw_path": path.relative_to(ROOT).as_posix(),
            "sha256": hashlib.sha256(raw).hexdigest(), "bytes": len(raw),
            "observed": observed})
    wrong_source_note = {
        "qualification_id": "NP:환경영향평가사",
        "existing_note_snapshot": old_note,
        "qnet_code_in_existing_url": "9696",
        "qnet_code_actual_identity": {"qnet_code": wrong_qnet_identity[0],
                                      "qualification_id": wrong_qnet_identity[1],
                                      "name": wrong_qnet_identity[2]},
        "proposed_replacement": {
            "url": SOURCES["keiti_2026_assessor_plan"], "label": "공식 출처",
            "kind": "official_notice",
            "note": "한국환경산업기술원의 확인 가능한 시행계획은 2026년 제27·28회입니다. 2027년 정확한 일정은 전용 에코스퀘어 포털 원문에 접근하지 못해 아직 확인하지 못했습니다.",
            "status_label": "아직 확인 못함",
        },
        "database_written": False,
    }
    audit = {
        "checked_at_kst": datetime.now(timezone(timedelta(hours=9))).isoformat(timespec="seconds"),
        "scope": "Ten further national/professional or public qualifications whose exact catalog identity has no future event window on 2026-12-06",
        "official_snapshots": snapshots,
        "supporting_official_raw": supporting_official_raw,
        "web_rendered_official_observations": [
            {"source": "kpc_lab_safety", "official_url": SOURCES["kpc_lab_safety"],
             "observed": "시험일정 없음; 2026년 제5회 최종합격 공고; 2027년 교육훈련 공고",
             "limitation": "Direct Python fetch was WAF-blocked. Official web-rendered page was inspected; no local official HTML body is claimed."},
            {"source": "kpc_smart_farming", "official_url": SOURCES["kpc_smart_farming"],
             "observed": "시험일정 없음; 2026년 제2회 자격증 발급·결과 발표 공고",
             "limitation": "Direct Python fetch was WAF-blocked. Official web-rendered page was inspected; no local official HTML body is claimed."},
            {"source": "kpc_sign_language", "official_url": SOURCES["kpc_sign_language"],
             "observed": "시험일정 없음; 최신 시험 시행 공고 2026년 제8회",
             "limitation": "Direct Python fetch was WAF-blocked. Official web-rendered page was inspected; no local official HTML body is claimed."},
        ],
        "qualifications": rows,
        "existing_source_note_identity_error": wrong_source_note,
        "new_verified_future_exam_dates_to_import": [],
        "database_written": False,
        "source_scope_warning": "A 2027 training plan, question-setting plan, result day for a 2026 exam, or a rough annual month range is not an exact upcoming exam date. Inaccessible schedule portals remain unconfirmed, not unpublished.",
    }
    AUDIT.write_text(json.dumps(audit, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"targets": len(rows), "snapshots": len(snapshots),
                      "access": {s["name"]: s["access"] for s in snapshots}}, ensure_ascii=False))


def verify() -> None:
    audit = json.loads(AUDIT.read_text(encoding="utf-8"))
    assert len(audit["qualifications"]) == 10
    assert len({row["qualification_id"] for row in audit["qualifications"]}) == 10
    assert audit["new_verified_future_exam_dates_to_import"] == []
    assert audit["database_written"] is False
    with sqlite3.connect(f"file:{ROOT / 'catalog.sqlite3'}?mode=ro", uri=True) as db:
        for row in audit["qualifications"]:
            qualification_row(db, row["qualification_id"])
    for snap in [*audit["official_snapshots"], *audit["supporting_official_raw"]]:
        if "raw_path" not in snap:
            continue
        raw = (ROOT / snap["raw_path"]).read_bytes()
        assert len(raw) == snap["bytes"]
        assert hashlib.sha256(raw).hexdigest() == snap["sha256"]
    print(json.dumps({"verified": True, "audit": AUDIT.name}, ensure_ascii=False))


if __name__ == "__main__":
    verify() if "--verify" in sys.argv else capture()
