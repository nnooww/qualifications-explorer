"""Audit current technical qualifications against official MOEL exam plans.

The 2026 plan identifies 491 HRDK subjects and names the other 49 subjects
under their administering institutions. The 2027 plan additionally identifies
the sole current subject omitted from 2026 exam administration: tower-crane
installation/dismantling, administered by KOSHA but without a 2027 exam.

This script reads archived official PDFs and the existing catalog database;
it never updates the database. It fails closed if a source document or the
expected catalog shape changes, so a new official plan must be reviewed.
"""

from __future__ import annotations

import hashlib
import json
import re
import sqlite3
from collections import Counter
from pathlib import Path

import fitz


ROOT = Path(__file__).resolve().parent
DB = ROOT / "catalog.sqlite3"
OUTPUT = ROOT / "moel_2026_institutions.json"

MOEL_2026_PAGE = "https://www.moel.go.kr/info/lawinfo/instruction/view.do?bbs_seq=20251200287"
MOEL_2027_PAGE = "https://www.moel.go.kr/news/notice/noticeView.do?bbs_seq=20261100752"
DOCUMENTS = {
    "2026_summary": {
        "path": ROOT / "raw/2026_national_technical_exam_plan_summary.pdf",
        "sha256": "4edfbd7ea08c5e994ca6c0fdeaa224c9d9477b85654d00b6dedbcae7aa5087fa",
        "pages": 7,
        "download_url": "https://www.moel.go.kr/common/downloadFile.do?file_seq=20251200484&bbs_seq=20251200287&bbs_id=9&file_ext=pdf",
        "announcement_url": MOEL_2026_PAGE,
    },
    "2026_full": {
        "path": ROOT / "raw/2026_national_technical_exam_plan_full.pdf",
        "sha256": "553b9c47668ab79da2851b265b62b9ec4c5da8a4cebda31ba8174e0df8b86420",
        "pages": 83,
        "download_url": "https://www.moel.go.kr/common/downloadFile.do?file_seq=20251200486&bbs_seq=20251200287&bbs_id=9&file_ext=pdf",
        "announcement_url": MOEL_2026_PAGE,
    },
    "2027_summary": {
        "path": ROOT / "raw/2027_national_technical_exam_plan_summary.pdf",
        "sha256": "1324610e1a3130ea69065c6e16d5e062dc43d845dd6070bbc145862d09f820ea",
        "pages": 7,
        "download_url": "https://www.moel.go.kr/common/downloadFile.do?file_seq=20261101474&bbs_seq=20261100752&bbs_id=9&file_ext=pdf",
        "announcement_url": MOEL_2027_PAGE,
    },
}

TITLE_2026 = "고용노동부 공고 제2025-412호, 2026년도 국가기술자격 검정시행계획"
TITLE_2027 = "고용노동부 공고 제2026-518호, 2027년도 국가기술자격 검정시행계획"

# Expanded only where the official summary table prints a stem with multiple
# grades (for example, 컴퓨터활용능력 with 서비스 1·2). These are exact catalog names.
# The second tuple member is the one-based PDF page of the 2026 summary table.
OTHER_INSTITUTIONS = {
    "대한상공회의소": (
        4,
        (
            "경영정보시각화능력", "워드프로세서", "컴퓨터활용능력1급", "컴퓨터활용능력2급",
            "전산회계운용사1급", "전산회계운용사2급", "전산회계운용사3급",
            "비서1급", "비서2급", "비서3급", "한글속기1급", "한글속기2급", "한글속기3급",
            "전자상거래관리사1급", "전자상거래관리사2급", "전자상거래운용사",
        ),
    ),
    "한국원자력안전기술원": (4, ("방사선관리기술사", "원자력발전기술사", "원자력기사")),
    "영화진흥위원회": (4, ("영사산업기사", "영사기능사")),
    "한국콘텐츠진흥원": (5, ("게임기획전문가", "게임그래픽전문가", "게임프로그래밍전문가")),
    "한국방송통신전파진흥원": (
        5,
        (
            "정보통신기술사", "통신설비기능장", "정보통신기사", "전파전자통신기사",
            "무선설비기사", "방송통신기사", "정보보안기사", "정보통신산업기사",
            "전파전자통신산업기사", "무선설비산업기사", "방송통신산업기사",
            "정보보안산업기사", "전파전자통신기능사", "무선설비기능사",
            "방송통신기능사", "정보통신기능사",
        ),
    ),
    "한국광해광업공단": (
        6,
        (
            "자원관리기술사", "광해방지기술사", "광해방지기사", "광산보안기사",
            "광산보안산업기사", "광산보안기능사", "시추기능사",
        ),
    ),
    "한국데이터산업진흥원": (6, ("빅데이터분석기사",)),
    "한국디자인진흥원": (6, ("서비스·경험디자인기사",)),
}

# The HRDK chapter's tables omit the grade suffix and occasionally print a
# shortened stem. Every override below is visually present in that chapter.
HRDK_PRINTED_STEMS = {
    "미용장": "미용",
    "보석감정사": "보석감정",
    "생물분류기사(동물)": "생물분류(동물)",
    "생물분류기사(식물)": "생물분류(식물)",
    "신재생에너지발전설비기능사(태양광)": "신재생에너지발전설비(태양광)",
    "염색기능사(침염)": "염색(침염)",
    "이용사": "이용",
    "이용장": "이용",
}


def compact(value: str) -> str:
    return re.sub(r"[^0-9A-Za-z가-힣]", "", value)


def open_checked_pdf(key: str) -> fitz.Document:
    record = DOCUMENTS[key]
    data = record["path"].read_bytes()
    actual_hash = hashlib.sha256(data).hexdigest()
    if actual_hash != record["sha256"]:
        raise ValueError(f"{key} SHA-256 mismatch: {actual_hash}")
    doc = fitz.open(stream=data, filetype="pdf")
    if len(doc) != record["pages"]:
        raise ValueError(f"{key} expected {record['pages']} pages, got {len(doc)}")
    return doc


def table_anchor(name: str) -> str:
    if name == "정보통신기능사":
        # Page 5 prints the new subject's stem only; grade is in its row.
        return "정보통신"
    for suffix in ("1급", "2급", "3급"):
        if name.endswith(suffix):
            return name[: -len(suffix)]
    return name


def hrdk_anchor(name: str) -> str:
    if name in HRDK_PRINTED_STEMS:
        return HRDK_PRINTED_STEMS[name]
    for suffix in ("기술사", "기능장", "산업기사", "기사", "기능사", "1급", "2급", "3급"):
        if name.endswith(suffix):
            return name[: -len(suffix)]
    return name


def read_catalog() -> tuple[list[sqlite3.Row], list[sqlite3.Row]]:
    connection = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
    connection.row_factory = sqlite3.Row
    try:
        all_rows = connection.execute(
            "SELECT id, name FROM qualification WHERE family='national_technical' ORDER BY id"
        ).fetchall()
        qnet_rows = connection.execute(
            """SELECT q.id, q.name, m.qnet_code, m.qnet_name
               FROM qualification q JOIN qnet_catalog_map m ON m.qualification_id=q.id
               WHERE q.family='national_technical' ORDER BY q.id"""
        ).fetchall()
    finally:
        connection.close()
    if len(all_rows) != 541 or len(qnet_rows) != 491:
        raise ValueError(f"Unexpected technical catalog shape: {len(all_rows)} total, {len(qnet_rows)} Q-Net")
    if len({row["id"] for row in all_rows}) != len(all_rows):
        raise ValueError("Duplicate technical qualification ID")
    if len({row["id"] for row in qnet_rows}) != len(qnet_rows):
        raise ValueError("Q-Net catalog contains multiple records for one qualification")
    if any(row["name"] != row["qnet_name"] for row in qnet_rows):
        raise ValueError("Q-Net subject name differs from the current catalog name")
    return all_rows, qnet_rows


def main() -> None:
    summary = open_checked_pdf("2026_summary")
    full = open_checked_pdf("2026_full")
    next_summary = open_checked_pdf("2027_summary")
    all_rows, qnet_rows = read_catalog()
    by_name = {row["name"]: row["id"] for row in all_rows}
    if len(by_name) != len(all_rows):
        raise ValueError("Technical qualification names are not unique")

    summary_page_1 = compact(summary[0].get_text())
    next_page_1 = compact(next_summary[0].get_text())
    if "고용노동부공고제2025412호" not in summary_page_1:
        raise ValueError("2026 MOEL announcement identifier not found")
    if "고용노동부공고제2026518호" not in next_page_1:
        raise ValueError("2027 MOEL announcement identifier not found")
    for institution, count in (("한국산업인력공단", 491), *(
        (name, len(names)) for name, (_, names) in OTHER_INSTITUTIONS.items()
    )):
        if f"{institution}{count}" not in summary_page_1:
            raise ValueError(f"2026 summary institution/count not found: {institution}, {count}")
        if institution not in next_page_1:
            raise ValueError(f"2027 summary no longer names institution: {institution}")

    by_id: dict[str, dict[str, str]] = {}
    evidence_pages: dict[str, dict[str, object]] = {}
    chapter_pages = [(i + 1, compact(full[i].get_text())) for i in range(4, 31)]
    if "한국산업인력공단" not in compact(full[2].get_text()):
        raise ValueError("HRDK chapter heading missing from 2026 full plan")

    for row in qnet_rows:
        name, identifier = row["name"], row["id"]
        anchor = compact(hrdk_anchor(name))
        # Prefer the subject tables (PDF pages 16-23), then other HRDK pages
        # for 2026 newly introduced or continuous-exam subjects.
        table_hits = [page for page, text in chapter_pages if 16 <= page <= 23 and anchor in text]
        other_hits = [page for page, text in chapter_pages if anchor in text]
        hits = table_hits or other_hits
        if not hits:
            raise ValueError(f"HRDK subject absent from its official 2026 chapter: {name}")
        by_id[identifier] = {
            "name": name,
            "institution": "한국산업인력공단",
            "source_url": MOEL_2026_PAGE,
            "source_title": TITLE_2026,
            "provider": "고용노동부",
        }
        evidence_pages[identifier] = {
            "document": "2026_full", "pdf_page": hits[0], "printed_chapter": "1. 한국산업인력공단",
            "matched_stem": hrdk_anchor(name),
        }

    expected_non_hrdk = sum(len(names) for _, names in OTHER_INSTITUTIONS.values())
    if expected_non_hrdk != 49:
        raise ValueError(f"Expected 49 non-HRDK subjects, got {expected_non_hrdk}")
    for institution, (pdf_page, names) in OTHER_INSTITUTIONS.items():
        page_text = compact(summary[pdf_page - 1].get_text())
        if institution not in page_text:
            raise ValueError(f"Institution heading absent from summary page {pdf_page}: {institution}")
        for name in names:
            if name not in by_name:
                raise ValueError(f"Official 2026 subject absent from current catalog: {name}")
            identifier = by_name[name]
            if identifier in by_id:
                raise ValueError(f"Conflicting administering institutions: {name}")
            anchor = table_anchor(name)
            if compact(anchor) not in page_text:
                raise ValueError(f"Subject anchor absent from summary page {pdf_page}: {name}")
            by_id[identifier] = {
                "name": name,
                "institution": institution,
                "source_url": MOEL_2026_PAGE,
                "source_title": TITLE_2026,
                "provider": "고용노동부",
            }
            evidence_pages[identifier] = {
                "document": "2026_summary", "pdf_page": pdf_page,
                "printed_chapter": institution, "matched_stem": anchor,
            }

    tower_name = "타워크레인설치·해체기능사"
    tower_id = by_name[tower_name]
    if tower_id in by_id:
        raise ValueError("Tower-crane installation must not be counted in the 2026 exam plan")
    if "타워크레인설치해체기능사한국산업안전보건공단" not in next_page_1:
        raise ValueError("2027 official KOSHA footnote not found")
    if "검정형미실시" not in next_page_1:
        raise ValueError("2027 official no-exam footnote not found")
    by_id[tower_id] = {
        "name": tower_name,
        "institution": "한국산업안전보건공단",
        "source_url": MOEL_2027_PAGE,
        "source_title": TITLE_2027,
        "provider": "고용노동부",
    }
    evidence_pages[tower_id] = {
        "document": "2027_summary", "pdf_page": 1,
        "printed_chapter": "기관별 검정시행 종목 수의 각주",
        "matched_stem": "타워크레인설치해체기능사",
        "exam_note": "2027년 검정형 미실시 (기관 내부 사정)",
    }
    if set(by_id) != {row["id"] for row in all_rows}:
        missing = sorted({row["id"] for row in all_rows} - set(by_id))
        raise ValueError(f"Unmatched technical qualifications: {missing}")

    counts = dict(sorted(Counter(item["institution"] for item in by_id.values()).items()))
    result = {
        "by_id": dict(sorted(by_id.items())),
        "audit": {
            "method": "Official MOEL 2026 plan, exact catalog names, Q-Net map, and pinned PDF text; 2027 footnote for tower-crane installation",
            "documents": {key: {k: v for k, v in record.items() if k != "path"} | {"filename": record["path"].name}
                          for key, record in DOCUMENTS.items()},
            "catalog_total": len(all_rows),
            "matched_by_2026_hrdk_chapter": len(qnet_rows),
            "matched_by_2026_other_institution_tables": expected_non_hrdk,
            "matched_by_2027_footnote": 1,
            "unmatched_ids": [],
            "institution_counts": counts,
            "pdf_evidence_by_id": dict(sorted(evidence_pages.items())),
            "caveat": "The 2027 footnote names KOSHA as administrator of tower-crane installation/dismantling, but says it will not conduct an exam-form test in 2027.",
        },
    }
    OUTPUT.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"Wrote {OUTPUT}: {len(by_id)} exact IDs, {len(counts)} institutions")
    for institution, count in counts.items():
        print(f"  {institution}: {count}")


if __name__ == "__main__":
    main()
