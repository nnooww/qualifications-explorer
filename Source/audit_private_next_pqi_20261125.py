"""Audit every current PQI detail in five additional large issuer groups."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import audit_private_six_issuers_20261125 as base


ROOT = Path(__file__).resolve().parent
base.ISSUERS = (
    "한국자격인증교육원",
    "창의와인성 사회적협동조합",
    "한국산업자격협회(KLA)",
    "사단법인국제민간자격전문협회",
    "(사)한국능력교육개발원",
)
base.ARCHIVE = ROOT / "raw" / "private_next_pqi_details_20261125.zip"
base.OUTPUT = ROOT / "audit_private_next_pqi_20261125.json"


if __name__ == "__main__":
    result = base.audit()
    result["scope"] = "Every current PQI registration detail for five named additional private issuers, with exact registration/name/issuer checks."
    base.OUTPUT.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({
        "checked": result["qualifications_checked"],
        "status_counts": result["status_counts"],
        "archive_sha256": hashlib.sha256(base.ARCHIVE.read_bytes()).hexdigest(),
    }, ensure_ascii=False))
