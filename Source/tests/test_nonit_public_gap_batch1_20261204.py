"""Guard the 2026-12-04 official-source gap audit from unsupported dates."""

import hashlib
import json
from pathlib import Path

from bs4 import BeautifulSoup


ROOT = Path(__file__).resolve().parents[1]
AUDIT = ROOT / "audit_nonit_public_gap_batch1_20261204.json"


def _audit():
    return json.loads(AUDIT.read_text(encoding="utf-8"))


def test_official_snapshots_are_pinned_and_audit_has_no_invented_events():
    audit = _audit()
    assert audit["catalog_writes"] == 0
    assert audit["new_exam_events"] == 0
    assert len(audit["source_pages"]) == 17
    for source in audit["source_pages"].values():
        raw = ROOT / source["raw_path"]
        data = raw.read_bytes()
        assert hashlib.sha256(data).hexdigest() == source["sha256"]
        assert len(data) == source["bytes"]
        assert source["http_status"] == 200
    assert all("exam_start" not in finding for finding in audit["findings"])


def test_ged_content_plan_is_not_treated_as_a_scheduled_round():
    audit = _audit()
    findings = [f for f in audit["findings"] if f.get("qualification_ids") == [
        "PUBLIC:ged-elementary", "PUBLIC:ged-middle", "PUBLIC:ged-high"
    ]]
    assert {f["year"] for f in findings} == {2027, 2028}
    assert all("region" in f for f in findings)
    for key in ("ged_incheon_notices", "ged_chungbuk_notices"):
        html = (ROOT / audit["source_pages"][key]["raw_path"]).read_bytes()
        text = BeautifulSoup(html, "html.parser").get_text(" ", strip=True)
        assert "2027" in text
        assert "2028" not in text
    assert (ROOT / audit["source_pages"]["ged_chungbuk_2027_content_pdf"]["raw_path"]).read_bytes().startswith(b"%PDF-")


def test_private_registration_numbers_remain_distinct():
    findings = _audit()["findings"]
    by_id = {qid: finding for finding in findings for qid in finding.get("qualification_ids", [])}
    assert by_id["P:2020-005716"]["state"].startswith("issuer_center_course_assessment")
    assert by_id["P:2022-005386"]["state"].startswith("issuer_self_paced")
    assert by_id["P:2018-001151"]["state"] == "issuer_identity_unresolved_do_not_assign_dates"
    assert by_id["P:2018-004718"]["state"] == "future_issuer_date_not_machine_visible_on_checked_pages"
