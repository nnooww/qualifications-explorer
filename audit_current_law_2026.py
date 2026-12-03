"""Extract the current 2026 national technical qualification list from law Annex 2.

Source: National Technical Qualifications Act Enforcement Rule, Annex 2,
effective through 2026-12-31. The script audits the local Q-Net catalog and
never mutates catalog.sqlite3.
"""

from __future__ import annotations

import collections
import datetime
import hashlib
import json
import re
import sqlite3
from pathlib import Path
from zoneinfo import ZoneInfo

import fitz
import requests


ROOT = Path(__file__).resolve().parent
OUTPUT = ROOT / "audit_current_law_2026.json"
RAW_PDF = ROOT / "raw" / "current_technical_law_2026.pdf"
LAW_URL = "https://www.law.go.kr/DRF/flDownload.do?flSeq=145049913"
GRADES = ["기술사", "기능장", "기사", "산업기사", "기능사", "1급", "2급", "3급", "단일등급"]
EXPECTED_COUNTS = [84, 30, 116, 116, 160, 10, 10, 3, 12]
# The annex is A4 portrait and uses identical qualification columns on all pages.
X_EDGES = [170.548, 205.929, 237.832, 271.054, 303.437,
           349.312, 386.672, 432.008, 475.904, 533.793]
PAGE_BREAK_MERGES = [(1, "산업기사", "철도", 2, "운송")]
ROW_SPLITS = [
    (6, "기술사", "전기응용전기철도철도신호", ["전기응용", "전기철도", "철도신호"]),
    (6, "기사", "전기공사전기철도철도신호", ["전기공사", "전기철도", "철도신호"]),
    (6, "산업기사", "전기공사전기철도철도신호", ["전기공사", "전기철도", "철도신호"]),
]
QNET_LAW_EQUIVALENTS = {
    "7957": "미용네일기능사",
    "7967": "미용메이크업기능사",
    "7937": "미용일반기능사",
    "7947": "미용피부기능사",
    "3924": "미용기능장",
    "7980": "보석감정기능사",
    "1989": "생물분류동물기사",
    "1988": "생물분류식물기사",
    "1900": "소방설비기계분야기사",
    "1910": "소방설비전기분야기사",
    "2900": "소방설비기계분야산업기사",
    "2910": "소방설비전기분야산업기사",
    "7114": "신재생에너지발전설비태양광기능사",
    "1114": "신재생에너지발전설비태양광기사",
    "2114": "신재생에너지발전설비태양광산업기사",
    "7302": "염색날염기능사",
    "7301": "염색침염기능사",
    "7908": "이용기능사",
    "3925": "이용기능장",
}


def normalized(value: str) -> str:
    return re.sub(r"[^0-9A-Za-z가-힣]", "", value).lower()


def row_boundaries(page: fitz.Page, table_bbox: tuple) -> list[float]:
    ys: dict[float, list[tuple[float, float]]] = collections.defaultdict(list)
    for drawing in page.get_drawings():
        for item in drawing["items"]:
            if item[0] != "l":
                continue
            start, end = item[1], item[2]
            if abs(start.y - end.y) >= 0.2:
                continue
            if not (table_bbox[1] - 0.5 <= start.y <= table_bbox[3] + 0.5):
                continue
            ys[round(start.y, 1)].append((start.x, end.x))
    bounds = [table_bbox[1], table_bbox[3]]
    for y, segments in ys.items():
        if min(start for start, _ in segments) < X_EDGES[0] + 1 and max(end for _, end in segments) > X_EDGES[-1] - 1:
            if table_bbox[1] + 0.4 < y < table_bbox[3] - 0.4:
                bounds.append(y)
    return sorted(set(bounds))


def extract(doc: fitz.Document) -> list[dict]:
    records = []
    for page_number, page in enumerate(doc):
        table = max(page.find_tables().tables,
                    key=lambda item: (item.bbox[2] - item.bbox[0]) * (item.bbox[3] - item.bbox[1]))
        bounds = row_boundaries(page, table.bbox)
        words = page.get_text("words")
        for top, bottom in zip(bounds, bounds[1:]):
            if bottom - top < 4:
                continue
            for grade_index, (left, right) in enumerate(zip(X_EDGES, X_EDGES[1:])):
                matches = [word for word in words
                           if top + 0.2 <= (word[1] + word[3]) / 2 < bottom - 0.2
                           and left + 0.2 <= (word[0] + word[2]) / 2 < right - 0.2]
                matches.sort(key=lambda word: (round(word[1] / 3), word[0]))
                raw_base_name = re.sub(r"\s+", "", "".join(word[4] for word in matches))
                raw_base_name = raw_base_name.replace("\u119e", "·")
                base_name = normalized(raw_base_name)
                if not base_name or base_name.isdigit() or base_name in GRADES:
                    continue
                # Page 1 starts with the table header; skip the four captions.
                if page_number == 0 and top < 161.8:
                    continue
                grade = GRADES[grade_index]
                full_name = base_name + ("" if grade == "단일등급" else grade)
                records.append({"name": full_name, "base_name": base_name,
                                "display_name": raw_base_name + ("" if grade == "단일등급" else grade),
                                "grade": grade, "page": page_number + 1,
                                "row_top": round(top, 1),
                                "source_url": LAW_URL})
    # One qualification name continues on the next page.
    for left_page, grade, left_name, right_page, right_name in PAGE_BREAK_MERGES:
        left = next(record for record in records if record["page"] == left_page
                    and record["grade"] == grade and record["base_name"] == left_name)
        right = next(record for record in records if record["page"] == right_page
                     and record["grade"] == grade and record["base_name"] == right_name)
        left["base_name"] += right["base_name"]
        left["name"] = left["base_name"] + grade
        left["display_name"] = left["name"]
        left["continued_on_page"] = right_page
        records.remove(right)
    # Three closely spaced electric qualification rows have no PDF divider.
    for page_number, grade, combined, names in ROW_SPLITS:
        original = next(record for record in records if record["page"] == page_number
                        and record["grade"] == grade and record["base_name"] == combined)
        index = records.index(original)
        records[index:index + 1] = [
            {**original, "base_name": name, "name": name + grade,
             "display_name": name + grade,
             "split_from_pdf_row": combined}
            for name in names
        ]
    for index, record in enumerate(records, 1):
        record["law_index"] = index
    return records


def audit(records: list[dict]) -> dict:
    connection = sqlite3.connect(ROOT / "catalog.sqlite3")
    connection.row_factory = sqlite3.Row
    try:
        qnet = [dict(row) for row in connection.execute("""
            SELECT m.qnet_code, q.id, q.name,
                   EXISTS (SELECT 1 FROM exam_event e
                           WHERE e.qualification_id=q.id AND e.schedule_year='2026')
                   AS scheduled_2026
            FROM qualification q JOIN qnet_catalog_map m ON m.qualification_id=q.id
            WHERE q.family='national_technical'
        """)]
    finally:
        connection.close()
    by_name = collections.defaultdict(list)
    for record in records:
        by_name[normalized(record["name"])].append(record)
    matches, missing, equivalents = [], [], []
    used_law_names = set()
    for row in qnet:
        found = by_name.get(normalized(row["name"]), [])
        method = "exact"
        if not found and row["qnet_code"] in QNET_LAW_EQUIVALENTS:
            found = by_name.get(normalized(QNET_LAW_EQUIVALENTS[row["qnet_code"]]), [])
            method = "equivalent"
        result = {"qnet_code": row["qnet_code"], "qualification_id": row["id"],
                  "name": row["name"], "scheduled_2026": bool(row["scheduled_2026"]),
                  "law_matches": len(found),
                  "law_index": found[0]["law_index"] if len(found) == 1 else None,
                  "law_name": found[0]["display_name"] if len(found) == 1 else None}
        if found:
            assert len(found) == 1, result
            used_law_names.add(normalized(found[0]["name"]))
            (matches if method == "exact" else equivalents).append(result)
        else:
            missing.append(result)
    law_without_qnet = [record for record in records
                        if normalized(record["name"]) not in used_law_names]
    assert len(matches) + len(equivalents) + len(missing) == 513
    return {"qnet_exact_matches": matches,
            "qnet_equivalent_matches": equivalents,
            "qnet_not_in_current_law": missing,
            "law_without_qnet": law_without_qnet}


def main() -> None:
    response = requests.get(LAW_URL, timeout=45)
    response.raise_for_status()
    pdf_bytes = response.content
    RAW_PDF.write_bytes(pdf_bytes)
    doc = fitz.open(stream=pdf_bytes, filetype="pdf")
    records = extract(doc)
    counts = {grade: sum(record["grade"] == grade for record in records) for grade in GRADES}
    data = {
        "source_url": LAW_URL,
        "source_sha256": hashlib.sha256(pdf_bytes).hexdigest(),
        "retrieved_at_kst": datetime.datetime.now(ZoneInfo("Asia/Seoul")).isoformat(timespec="seconds"),
        "source_heading": "국가기술자격법 시행규칙 별표 2, 2025.9.1. 개정; 2026년 현행",
        "expected_count": sum(EXPECTED_COUNTS),
        "extracted_count": len(records),
        "expected_by_grade": dict(zip(GRADES, EXPECTED_COUNTS)),
        "extracted_by_grade": counts,
        "records": records,
        "audit": audit(records),
    }
    OUTPUT.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({key: data[key] for key in ("expected_count", "extracted_count", "expected_by_grade", "extracted_by_grade")}, ensure_ascii=False))
    print("qnet_exact", len(data["audit"]["qnet_exact_matches"]))
    print("qnet_equivalent", len(data["audit"]["qnet_equivalent_matches"]))
    print("qnet_not_in_law", len(data["audit"]["qnet_not_in_current_law"]))
    print("law_without_qnet", len(data["audit"]["law_without_qnet"]))


if __name__ == "__main__":
    main()
