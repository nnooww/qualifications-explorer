"""Audit the remaining high-acquisition PQI cohort without inventing dates.

Nine undated qualifications are checked here; the tenth, CBAW coffee-barista,
has its separate 22-session importer and audit. Shared DB is read only.
"""

from __future__ import annotations

import concurrent.futures
import datetime as dt
import hashlib
import json
import pathlib
import sqlite3

import bs4
import requests

from audit_private_fourth10_20261205_agent import row_value


ROOT = pathlib.Path(__file__).resolve().parent
RAW = ROOT / "raw"
AS_OF = "2026-12-06"
IDS = (
    "P:2023-006090", "P:2013-0972", "P:2009-0207",
    "P:2015-000456", "P:2018-002754", "P:2023-005987",
    "P:2020-005038", "P:2021-005427", "P:2010-0482",
)
OFFICIAL = {
    "kutest_landing": ("https://kutest.kr/", "utf-8", None),
    "kutest_config": ("https://kutest.kr/config.js", "utf-8", None),
    "kutest_public_api": ("https://api.kutest.kr/tests/", "utf-8", 401),
    "kofa_redirect": ("http://kofa.co.kr/", "euc-kr", None),
    "ekcdi_guide": ("https://www.ekcdi.co.kr/html/notice/guide.php?bc_id=bbs_guide&mode=view&seq=7", "utf-8", None),
    "hanjin_license": ("https://www.hanjinsabre.com/Education/License", "utf-8", None),
    "kdca_exam": ("https://kdca.io/exam?ct=nft", "utf-8", None),
    "eva_home": ("https://www.evawpet.com/", "utf-8", None),
    "fp_cpe": ("https://test.fpkorea.com/schedule/?ct=cpe", "utf-8", None),
    "hbaduk_main": ("http://www.hbaduk.com/main.html", "euc-kr", None),
}
OFFICIAL_BY_ID = {
    "P:2023-006090": ["kutest_landing", "kutest_config", "kutest_public_api"],
    "P:2013-0972": ["kofa_redirect"],
    "P:2009-0207": ["ekcdi_guide"],
    "P:2015-000456": [],
    "P:2018-002754": ["hanjin_license"],
    "P:2023-005987": ["kdca_exam"],
    "P:2020-005038": ["eva_home"],
    "P:2021-005427": ["fp_cpe"],
    "P:2010-0482": ["hbaduk_main"],
}
NOTES = {
    "P:2023-006090": (
        "official_spa_calendar_login_restricted",
        "PQI identifies KBT English Education and kutest.kr. Its landing page is a client-rendered app; its configured official /tests/ API returned 401 without an account. No publicly verified future sitting was available from these primary endpoints.",
    ),
    "P:2013-0972": (
        "issuer_site_redirect_target_unavailable",
        "PQI points to kofa.co.kr, whose HTTP landing page meta-redirects to bulnan.co.kr. That target failed DNS resolution during this audit; the HTTPS kofa endpoint also failed TLS verification. No official future calendar could be read.",
    ),
    "P:2009-0207": (
        "individual_exam_datetime_selected_after_training",
        "The issuer's 6 Sigma qualification guidance says candidates select their preferred exam date/time after training. This is an individual assessment, so no common future exam day is published.",
    ),
    "P:2015-000456": (
        "listed_issuer_domain_unresolved",
        "PQI points to cbak.co.kr for this issuer. Both apex and www, HTTP and HTTPS, failed DNS resolution. The similarly named cbaw.co.kr is a different issuer and registration number; its 22 published exam sittings must not be mapped here.",
    ),
    "P:2018-002754": (
        "issuer_credential_guide_no_future_calendar",
        "Hanjin Sabre's official credential page explicitly identifies registration 2018-002754 and grades 1/2, but provides no 2026-12/2027/2028 sitting date. Course dates are distinct.",
    ),
    "P:2023-005987": (
        "issuer_online_exam_no_dated_public_sitting",
        "The issuer's NFT exam system explicitly identifies registration 2023-005987 and provides online study and examination/application links, but no dated shared future sitting on the checked public page.",
    ),
    "P:2020-005038": (
        "issuer_training_site_no_exam_calendar",
        "PQI points to evawpet.com. Its public pet grooming academy home shows training information, without a dated 2026-12/2027/2028 exam for registration 2020-005038.",
    ),
    "P:2021-005427": (
        "2027_round_unpublished_last_2026_result_past",
        "The 한국FP협회 official CPE schedule lists only 2026 rounds. Its last displayed round was 2026-11-07 with result 2026-11-19; both passed. No exact 2027 date is published there.",
    ),
    "P:2010-0482": (
        "issuer_site_integrity_problem_no_official_calendar",
        "PQI identifies 한국바둑협회/hbaduk.com, distinct from 한국기원/baduk.or.kr. The HTTP main page contains unrelated advertising/spam and old 2019 association items, with no trustworthy dated qualification schedule. HTTPS certificate validation fails.",
    ),
}


def fetch(url: str, name: str, encoding: str, expected_error: int | None = None) -> tuple[dict, str]:
    r = requests.get(url, timeout=25, headers={"User-Agent": "Mozilla/5.0"})
    if expected_error is None:
        r.raise_for_status()
    elif r.status_code != expected_error:
        raise ValueError(f"Expected HTTP {expected_error} from {url}, got {r.status_code}")
    body = r.content
    path = RAW / name
    path.write_bytes(body)
    source = {
        "url": url,
        "raw_path": str(path.relative_to(ROOT)).replace("\\", "/"),
        "sha256": hashlib.sha256(body).hexdigest(),
        "bytes": len(body),
        "http_status": r.status_code,
        "encoding": encoding,
    }
    return source, body.decode(encoding, errors="replace")


def pqi_one(q: dict, acquisition: dict) -> dict:
    reg = q["registration_number"]
    source, html = fetch(
        acquisition["detail_url"],
        f"private_ninth10_pqi_{reg.replace('-', '_')}_20261206_agent.html",
        "utf-8",
    )
    soup = bs4.BeautifulSoup(html, "html.parser")
    if row_value(soup, "등록번호") != reg:
        raise ValueError(f"PQI registration mismatch for {reg}")
    if q["managing_body"] not in row_value(soup, "자격발급기관"):
        raise ValueError(f"PQI issuer mismatch for {reg}")
    schedule = row_value(soup, "검정시행일정")
    if schedule:
        raise ValueError(f"Unexpected newly published PQI calendar for {reg}: {schedule}")
    source.update({
        "registration_matched": True,
        "issuer_matched": q["managing_body"],
        "listed_homepage": row_value(soup, "홈페이지"),
        "published_exam_schedule": schedule,
    })
    status, finding = NOTES[q["id"]]
    return {
        "qualification_id": q["id"],
        "name": q["name"],
        "issuer": q["managing_body"],
        "registration_number": reg,
        "acquisitions_2025": acquisition["list_count_2025"],
        "catalog_future_events": q["future_events"],
        "pqi_source": source,
        "official_source_keys": OFFICIAL_BY_ID[q["id"]],
        "status": status,
        "finding": finding,
    }


def main() -> None:
    RAW.mkdir(exist_ok=True)
    connection = sqlite3.connect(f"file:{ROOT / 'catalog.sqlite3'}?mode=ro", uri=True)
    connection.row_factory = sqlite3.Row
    acquired = {
        row["registration_number"]: row
        for row in json.loads((ROOT / "audit_pqi_acquisition_2025.json").read_text("utf-8"))["details"]
    }
    qualifications = []
    for qid in IDS:
        row = connection.execute(
            "SELECT id,name,managing_body,status,registration_number FROM qualification WHERE id=?", (qid,)
        ).fetchone()
        assert row is not None, qid
        q = dict(row)
        assert q["status"] == "등록완료"
        assert acquired[q["registration_number"]]["list_count_2025"] > 1000
        q["future_events"] = connection.execute(
            "SELECT count(*) FROM exam_event WHERE qualification_id=? "
            "AND (exam_start>=? OR result_date>=?)", (qid, AS_OF, AS_OF)
        ).fetchone()[0]
        assert q["future_events"] == 0, (qid, q["future_events"])
        qualifications.append(q)
    connection.close()
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        checked = list(pool.map(
            lambda q: pqi_one(q, acquired[q["registration_number"]]), qualifications
        ))
    official = {}
    for key, (url, encoding, expected_error) in OFFICIAL.items():
        ext = "json" if key == "kutest_public_api" else "js" if key == "kutest_config" else "html"
        source, text = fetch(url, f"private_ninth10_{key}_20261206_agent.{ext}", encoding, expected_error)
        if key == "ekcdi_guide":
            assert "시험 희망 일시" in text and "6시그마" in text
        elif key == "hanjin_license":
            assert "2018-002754" in text
        elif key == "kdca_exam":
            assert "2023-005987" in text and "온라인 시험" in text
        elif key == "fp_cpe":
            assert "연금상담전문가" in text and "2027" not in text
        elif key == "kofa_redirect":
            assert "bulnan.co.kr" in text
        elif key == "hbaduk_main":
            assert "한국바둑협회" in text and "2027" not in text
        official[key] = source
    audit = {
        "checked_at_kst": dt.datetime.now(dt.timezone(dt.timedelta(hours=9))).isoformat(timespec="seconds"),
        "scope": "Ninth cohort: nine current PQI private credentials with 2025 acquisitions >1000 and no future event on 2026-12-06. The tenth is CBAW coffee-barista P:2019-001960, audited separately with 22 exact future sittings.",
        "checked_count": len(checked),
        "separate_verified_cohort_member": {
            "qualification_id": "P:2019-001960",
            "audit_path": "audit_cbaw_coffee_future_20261206_agent.json",
            "confirmed_future_sittings": 22,
        },
        "new_confirmed_exam_or_result_events_in_this_audit": 0,
        "shared_db_modified": False,
        "official_sources": official,
        "access_failures": [
            {"url": "https://www.cbak.co.kr", "failure": "DNS resolution failed, as did apex and HTTP variants"},
            {"url": "http://www.bulnan.co.kr", "failure": "DNS resolution failed after kofa.co.kr meta redirect"},
            {"url": "https://www.hbaduk.com", "failure": "TLS certificate validation failed; HTTP main page captured"},
            {"url": "https://kofa.co.kr", "failure": "TLS certificate validation failed; HTTP redirect page captured"},
        ],
        "checked": checked,
        "method_limit": "No candidate date was inferred from an individual-selected test time, course date, expired 2026 round, a similarly named issuer, an inaccessible login or domain, or a contaminated page. Access failure does not prove no exam exists.",
    }
    path = ROOT / "audit_private_ninth10_20261206_agent.json"
    path.write_text(json.dumps(audit, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    for source in [*(row["pqi_source"] for row in checked), *official.values()]:
        if hashlib.sha256((ROOT / source["raw_path"]).read_bytes()).hexdigest() != source["sha256"]:
            raise ValueError(f"Raw hash mismatch: {source['raw_path']}")
    print(json.dumps({"audit": str(path), "undated_checked": len(checked), "separate_cbaw_events": 22}, ensure_ascii=True))


if __name__ == "__main__":
    main()
