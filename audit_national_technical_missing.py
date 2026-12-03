"""Explain national technical credentials with no saved future exam date."""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path


ROOT = Path(__file__).resolve().parent
PDF = ROOT / "raw" / "2027_national_technical_exam_plan_full.pdf"
MOEL = "https://www.moel.go.kr/news/notice/noticeView.do?bbs_seq=20261100752"
KST = timezone(timedelta(hours=9))


def main() -> None:
    audit = json.loads((ROOT / "schedule_coverage_audit.json").read_text(encoding="utf-8"))
    sources = json.loads((ROOT / "non_qnet_schedule_sources.json").read_text(encoding="utf-8"))
    exact = sources["by_qualification"]
    technical = [entry for entry in audit["national_without_saved_future_exam"]
                 if entry["family"] == "national_technical"]
    records = []
    for entry in technical:
        identifier = entry["id"]
        source = exact.get(identifier)
        if identifier == "LAW2026:226":
            source = sources["by_institution"]["한국산업안전보건공단"]
        if not source or not source.get("note"):
            raise ValueError(f"Missing published reason for {identifier}")
        records.append({
            "id": identifier,
            "name": entry["name"],
            "status_label": source.get("status_label"),
            "reason": source["note"],
            "next_exam_date": None,
            "official_schedule_url": source["url"],
        })
    output = {
        "checked_at_kst": datetime.now(KST).isoformat(timespec="seconds"),
        "official_plan_url": MOEL,
        "official_pdf_sha256": hashlib.sha256(PDF.read_bytes()).hexdigest(),
        "scope": "2026-11-25 currently searchable national technical credentials with no saved future exam",
        "missing_count": len(records),
        "reason_counts": {label: sum(row["status_label"] == label for row in records)
                          for label in sorted({row["status_label"] for row in records})},
        "qnet_live_audit": "audit_qnet_missing_live_20261125.json",
        "caveat": "A published 2027 abolition is prospective as of 2026-11-25. Rolling exam dates are chosen by area and venue; 2028 alternating-year exam days have not been announced.",
        "records": records,
    }
    target = ROOT / "audit_national_technical_missing_20261125.json"
    target.write_text(json.dumps(output, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({key: value for key, value in output.items() if key != "records"}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
