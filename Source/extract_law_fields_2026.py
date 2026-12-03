"""Extract official occupational fields for the 2026 technical qualification list.

The source PDF is National Technical Qualifications Act Enforcement Rule,
Annex 2. This script reads the local audited PDF and writes a JSON lookup by
the exact qualification name in audit_current_law_2026.json. It never changes
catalog.sqlite3.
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
LAW_AUDIT = ROOT / "audit_current_law_2026.json"
LAW_PDF = ROOT / "raw" / "current_technical_law_2026.pdf"
DATABASE = ROOT / "catalog.sqlite3"
OUTPUT = ROOT / "law_fields_2026.json"


def category(cell: str | None, digits: int) -> dict[str, str] | None:
    if not cell:
        return None
    compact = re.sub(r"\s+", "", cell.replace("ᆞ", "·").replace("ㆍ", "·"))
    match = re.fullmatch(rf"(\d{{{digits}}})(.+)", compact)
    if not match:
        return None
    name = re.sub(r"\((?:\d+(?:/\d+)?|-)\)$", "", match.group(2))
    return {"code": match.group(1), "name": name}


def extract_table_states(doc: fitz.Document) -> tuple[dict[int, list[tuple[float, dict | None, dict | None]]], list[dict]]:
    """Forward-fill the two left columns of the annex's merged-cell table."""
    states_by_page: dict[int, list[tuple[float, dict | None, dict | None]]] = {}
    issues: list[dict] = []
    major: dict[str, str] | None = None
    middle: dict[str, str] | None = None

    for page_number, page in enumerate(doc, 1):
        tables = page.find_tables().tables
        if not tables:
            raise ValueError(f"No table on law PDF page {page_number}")
        table = max(tables, key=lambda item: (item.bbox[2] - item.bbox[0]) * (item.bbox[3] - item.bbox[1]))
        cells = table.extract()
        if len(cells) != len(table.rows):
            raise ValueError(f"Table row mismatch on law PDF page {page_number}")

        states = []
        for row_index, (row, values) in enumerate(zip(table.rows, cells)):
            new_major = category(values[0], 2)
            new_middle = category(values[1], 3)
            if new_major:
                major = new_major
                middle = None
            if new_middle:
                middle = new_middle
            elif values[1] and middle and middle["name"].endswith("·"):
                # Middle field 172 crosses the page 5/6 boundary: "판금·제관·" + "새시".
                continuation = re.sub(r"\s+", "", values[1])
                continuation = re.sub(r"\((?:\d+(?:/\d+)?|-)\)$", "", continuation)
                middle["name"] += continuation
            if values[0] and not new_major and page_number > 1 and row_index > 0:
                issues.append({"page": page_number, "row": row_index, "column": "major", "text": values[0]})
            if values[1] and not new_middle and not (middle and middle["name"].endswith("·")) and page_number > 1 and row_index > 0:
                issues.append({"page": page_number, "row": row_index, "column": "middle", "text": values[1]})
            states.append((row.bbox[1], major, middle))
        states_by_page[page_number] = states
    return states_by_page, issues


def main() -> None:
    law_audit = json.loads(LAW_AUDIT.read_text(encoding="utf-8"))
    pdf_bytes = LAW_PDF.read_bytes()
    pdf_sha256 = hashlib.sha256(pdf_bytes).hexdigest()
    if pdf_sha256 != law_audit["source_sha256"]:
        raise ValueError("Local law PDF differs from audit_current_law_2026.json")

    with fitz.open(stream=pdf_bytes, filetype="pdf") as doc:
        states_by_page, parse_issues = extract_table_states(doc)

    law_fields_by_name: dict[str, dict] = {}
    duplicate_names = []
    unmapped = []
    for record in law_audit["records"]:
        name = record["name"]
        if name in law_fields_by_name:
            duplicate_names.append(name)
        states = [state for state in states_by_page[record["page"]]
                  if state[0] <= record["row_top"] + 0.5]
        if not states or not states[-1][1] or not states[-1][2]:
            unmapped.append(name)
            continue
        _, major, middle = states[-1]
        law_fields_by_name[name] = {
            "major_field_code": major["code"],
            "major_field": major["name"],
            "middle_field_code": middle["code"],
            "middle_field": middle["name"],
            "field_name": f"{major['name']} > {middle['name']}",
            "grade": record["grade"],
            "law_index": record["law_index"],
            "source_page": record["page"],
        }

    law_by_index = {record["law_index"]: record["name"] for record in law_audit["records"]}
    code_to_law_name = {
        item["qnet_code"]: law_by_index[item["law_index"]]
        for group in ("qnet_exact_matches", "qnet_equivalent_matches")
        for item in law_audit["audit"][group]
    }
    current_ids: dict[str, str] = {}
    by_name: dict[str, dict] = {}
    duplicate_current_names = []
    qnet_code_mismatches = []
    with sqlite3.connect(DATABASE) as connection:
        rows = connection.execute("""
            SELECT q.id, q.name, m.qnet_code, m.raw_payload_json
            FROM qualification q
            LEFT JOIN qnet_catalog_map m ON m.qualification_id = q.id
            WHERE q.family = 'national_technical'
        """)
        for identifier, qualification_name, qnet_code, payload_json in rows:
            if qnet_code:
                law_name = code_to_law_name.get(qnet_code)
            elif identifier.startswith("LAW2026:"):
                law_name = law_by_index.get(int(identifier.split(":", 1)[1]))
            else:
                law_name = qualification_name
            if law_name not in law_fields_by_name:
                unmapped.append(qualification_name)
                continue
            current_ids[identifier] = law_name
            if qualification_name in by_name:
                duplicate_current_names.append(qualification_name)
            by_name[qualification_name] = {
                **law_fields_by_name[law_name],
                "qualification_id": identifier,
                "law_name": law_name,
            }
            if payload_json:
                qnet = json.loads(payload_json)
                fields = law_fields_by_name[law_name]
                if (qnet.get("obligfldcd") != fields["major_field_code"] or
                        qnet.get("mdobligfldcd") != fields["middle_field_code"]):
                    qnet_code_mismatches.append({
                        "qualification_id": identifier,
                        "qnet_code": qnet_code,
                        "law_name": law_name,
                        "law_codes": [fields["major_field_code"], fields["middle_field_code"]],
                        "qnet_codes": [qnet.get("obligfldcd"), qnet.get("mdobligfldcd")],
                    })

    audit = {
        "law_record_count": len(law_audit["records"]),
        "mapped_law_record_count": len(law_fields_by_name),
        "mapped_name_count": len(by_name),
        "current_technical_id_count": len(current_ids),
        "law_major_field_count": len({state[1]["code"] for states in states_by_page.values()
                                      for state in states if state[1]}),
        "law_middle_field_count": len({state[2]["code"] for states in states_by_page.values()
                                       for state in states if state[2]}),
        "represented_major_field_count": len({item["major_field_code"] for item in by_name.values()}),
        "represented_middle_field_count": len({item["middle_field_code"] for item in by_name.values()}),
        "grade_counts": dict(Counter(item["grade"] for item in law_fields_by_name.values())),
        "duplicate_names": duplicate_names,
        "duplicate_current_names": duplicate_current_names,
        "unmapped_names": unmapped,
        "unparsed_field_cells": parse_issues,
        "qnet_code_mismatches": qnet_code_mismatches,
    }
    if (len(law_fields_by_name) != 541 or len(by_name) != 541 or len(current_ids) != 541 or
            audit["law_major_field_count"] != 26 or audit["law_middle_field_count"] != 61 or
            duplicate_names or duplicate_current_names or unmapped or parse_issues or qnet_code_mismatches):
        raise ValueError(f"Field mapping audit failed: {json.dumps(audit, ensure_ascii=False)}")

    result = {
        "source_url": law_audit["source_url"],
        "source_sha256": pdf_sha256,
        "source_heading": law_audit["source_heading"],
        "by_name": by_name,
        "audit": audit,
    }
    OUTPUT.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(audit, ensure_ascii=False))


if __name__ == "__main__":
    main()
