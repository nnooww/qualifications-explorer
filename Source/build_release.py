"""Build a checked, self-contained deployment bundle without API credentials."""

from __future__ import annotations

import gzip
import hashlib
import json
import shutil
import sqlite3
import sys
import uuid
import zipfile
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path


ROOT = Path(__file__).resolve().parent
WEB = ROOT / "web"
DIST = ROOT / "dist"
KST = timezone(timedelta(hours=9))
sys.path.insert(0, str(WEB))
import server  # noqa: E402: load the same source-file list as the application
from audit_schedule_coverage import audit as current_coverage  # noqa: E402


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def validate_catalog(path: Path) -> dict:
    today = datetime.now(KST).date().isoformat()
    with closing(sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True)) as connection:
        if connection.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise ValueError("Catalog integrity check failed")
        if connection.execute("PRAGMA foreign_key_check").fetchone():
            raise ValueError("Catalog has broken foreign keys")
        future_bad = connection.execute(
            "SELECT COUNT(*) FROM exam_event e JOIN source_dataset s ON s.id=e.source_id "
            "WHERE COALESCE(e.exam_end,e.exam_start)>=? AND "
            "((s.source_url IS NULL OR s.source_url='') OR "
            "(e.exam_end IS NOT NULL AND e.exam_start IS NOT NULL AND e.exam_end<e.exam_start) OR "
            "(e.registration_end IS NOT NULL AND e.registration_start IS NOT NULL "
            " AND e.registration_end<e.registration_start) OR "
            "(e.result_date IS NOT NULL AND e.exam_start IS NOT NULL "
            " AND e.result_date<e.exam_start))",
            (today,),
        ).fetchone()[0]
        if future_bad:
            raise ValueError(f"Future schedules without source or with invalid dates: {future_bad}")
        items = connection.execute(
            "SELECT COUNT(*) FROM qualification q WHERE "
            + server.visible_qualification_sql(connection)
        ).fetchone()[0]
        events = connection.execute("SELECT COUNT(*) FROM exam_event").fetchone()[0]
        if items < 60_000 or events < 1_000:
            raise ValueError("Catalog unexpectedly small")
        current_private = {
            row[0] for row in connection.execute(
                "SELECT id FROM qualification WHERE family='private' AND status='등록완료'"
            )
        }
        if set(server.PQI_DETAIL_IDS) != current_private:
            raise ValueError("Exact PQI detail links do not cover current private registrations")
        latest_pqi = connection.execute(
            "SELECT id FROM source_dataset WHERE id LIKE 'pqi_current_%' "
            "ORDER BY retrieved_at_kst DESC LIMIT 1"
        ).fetchone()
        if not latest_pqi or server.PQI_DETAIL_LINKS["source_id"] != latest_pqi[0]:
            raise ValueError("PQI detail links were built from an older registration snapshot")
        return {"searchable_qualification_rows": items, "exam_event_rows": events,
                "future_source_or_date_errors": future_bad,
                "exact_private_registration_links": len(current_private)}


def required_files() -> dict[Path, Path]:
    private_grade_report = json.loads(
        (ROOT / "audit_private_grade_lower_bounds_20261207.json").read_text(encoding="utf-8")
    )
    private_grade_raw = {
        ROOT / entry["raw_path"] for entry in private_grade_report["entries"]
    }
    roots = {
        ROOT / "law_fields_2026.json",
        ROOT / "pqi_detail_links.json",
        server.SCHEDULE_SOURCES_FILE,
        *(ROOT / name for name in server.INSTITUTION_FILES),
        *server.PRIVATE_SOURCE_FILES,
        *server.QUALIFICATION_SOURCE_FILES,
    }
    web_files = {
        WEB / "server.py", WEB / "live_schedule.py", WEB / "search_index.py",
        WEB / "search_aliases.json", WEB / "wsgi.py", WEB / "serve_release.py",
        *(path for path in (WEB / "public").glob("*") if path.is_file()),
    }
    others = {
        ROOT / "requirements-runtime.txt", ROOT / "README.md", ROOT / "RELEASE.md",
        ROOT / "audit_private_grade_lower_bounds_20261207.json",
        *private_grade_raw,
        ROOT / "schedule_coverage_audit.json",
        ROOT / "audit_schedule_explanations_20261125.json",
        ROOT / "audit_pqi_detail_links.json",
        ROOT / "audit_pqi_detail_gap_enrichment.json",
        ROOT / "audit_pqi_recent_detail_gaps.json",
        ROOT / "audit_pqi_recent_detail_pages_20261201.json",
        ROOT / "audit_pqi_registration_date_website_sources_20261201.json",
        ROOT / "audit_kidi_insurance_2026_20261201.json",
        ROOT / "audit_fsc_cpa_2027_20261201.json",
        ROOT / "audit_kifds_tree_doctor_info_20261201.json",
        ROOT / "audit_kuksiwon_two_unannounced_20261201.json",
        ROOT / "audit_health_result_anomalies_20261201.json",
        ROOT / "audit_national_technical_duty_overviews_20261201.json",
        ROOT / "audit_qnet_professional_overviews_20261201.json",
        ROOT / "audit_qnet_korean_teacher_exam_overview_20261201.json",
        ROOT / "audit_kuksiwon_professional_overviews_20261201.json",
        ROOT / "audit_transport_professional_overviews_20261201.json",
        ROOT / "audit_qnet_technical_overviews_20261201.json",
        ROOT / "audit_nonqnet_technical_overviews_20261201.json",
        ROOT / "audit_nonqnet_technical_extra_overviews_20261201.json",
        ROOT / "qnet_technical_reviewed_summaries_20261201.json",
        ROOT / "audit_fta_origin_2027.json",
        ROOT / "audit_private_new_notice_recheck_20261201.json",
        ROOT / "audit_famous_nonit_schedule_20261201.json",
        ROOT / "audit_it_priority_schedule_recheck_20261201.json",
        ROOT / "audit_2027_technologist_oral_registration_20261201.json",
        ROOT / "audit_kbi_2027_20261201.json",
        ROOT / "audit_korcham_2027_dec01_plan.json",
        ROOT / "audit_kca_professional_2027.json",
        ROOT / "audit_kofia_2027_check_20261201.json",
        ROOT / "audit_daehan_hanja_2027_20261201.json",
        ROOT / "audit_it_2027_source_access_20261201.json",
        ROOT / "audit_qnet_heritage_windows_2027.json",
        ROOT / "raw" / "kbi_exam_calendar_2027_20261201.json",
        ROOT / "raw" / "kcci_2027_examschedule01.jpg",
        ROOT / "audit_kcci_2027_official_schedule_revalidation_20261206_agent.json",
        ROOT / "raw" / "kca_2027_annual_national.html",
        ROOT / "raw" / "kofia_annual_all_20261201.json",
        ROOT / "raw" / "hanja_daehan_2027_info01_20261201.html",
        ROOT / "raw" / "qnet_2027_heritage_functionary_preliminary.pdf",
        ROOT / "raw" / "qnet_professional_2027_preplan_20261128.hwp",
        ROOT / "raw" / "history_exam_2027_notice.html",
        ROOT / "raw" / "public_kiip_2026_plan.pdf",
        ROOT / "raw" / "public_kiip_2026_final_evaluation.pdf",
        ROOT / "raw" / "public_kiip_2026_cbt_26.pdf",
        ROOT / "raw" / "public_ged_2027_content_plan.pdf",
        ROOT / "raw" / "public_csat_2029_release.hwpx",
        ROOT / "raw" / "public_exams_20261203_evidence.json",
        ROOT / "raw" / "dataq_2027_notice_page1.jpg",
        ROOT / "raw" / "dataq_2027_notice_page2.jpg",
        ROOT / "raw" / "dataq_2027_notice_page3.jpg",
        ROOT / "raw" / "kcg_lifeguard_exam_20261125.json",
        ROOT / "raw" / "kdima_dec2026_notice_1631.txt",
        ROOT / "raw" / "topas_online_test_20261206.html",
        ROOT / "audit_topas_live_recheck_20261206.json",
        ROOT / "audit_topas_live_import_20261206.json",
        ROOT / "audit_kpc_live_2027.json",
        ROOT / "raw" / "kpc_2027_live_20261206.html",
        ROOT / "audit_eomun_hanja_2027.json",
        ROOT / "raw" / "eomun_hanja_2027_popup_20261206.jpg",
        ROOT / "raw" / "eomun_hanja_home_2027_live_20261206.html",
        ROOT / "raw" / "eomun_hanja_regular_2027_live_20261206.html",
        ROOT / "audit_kaeia_erp_2027_round50_20261206_child.json",
        ROOT / "raw" / "kaeia_erp_2027_round50_20261206_child.html",
        ROOT / "audit_kcp_clinical_psychologist_2027_private_high_agent.json",
        *(ROOT / "raw" / "kcp_clinical_2027_private_high_agent").glob("*"),
        ROOT / "audit_jidosa_round122_2027_private_high_agent.json",
        *(ROOT / "raw" / "jidosa_round122_2027_private_high_agent").glob("*"),
        ROOT / "audit_hcakorea_ncs_coordinator_132_202612_private_high_agent.json",
        *(ROOT / "raw" / "hcakorea_ncs_coordinator_132_202612_private_high_agent").glob("*"),
        ROOT / "audit_private_mid15_historical_grade_20261206_private_high_agent.json",
        *(ROOT / "raw" / "private_mid15_historical_grade_20261206_private_high_agent").glob("*"),
        ROOT / "audit_two_manager_corrections_20261206_agent.json",
        *(ROOT / "raw" / "two_manager_corrections_20261206_agent").glob("*"),
        ROOT / "audit_childcare_director_manager_20261206_agent.json",
        *(ROOT / "raw" / "childcare_director_manager_20261206_agent").glob("*"),
        ROOT / "audit_ten_national_public_2027_recheck_20261206_agent.json",
        *(ROOT / "raw" / "ten_national_public_2027_recheck_20261206_agent").glob("*"),
        ROOT / "audit_next_ten_national_public_2027_recheck_20261206_agent.json",
        *(ROOT / "raw" / "next_ten_national_public_2027_recheck_20261206_agent").glob("*"),
        ROOT / "audit_third_ten_national_public_2027_recheck_20261206_agent.json",
        ROOT / "audit_environmental_assessor_source_identity_correction_20261206_agent.json",
        *(ROOT / "raw" / "third_ten_national_public_2027_recheck_20261206_agent").glob("*"),
        ROOT / "audit_fifth_ten_national_public_2027_recheck_20261206_agent.json",
        *(ROOT / "raw" / "fifth_ten_national_public_2027_recheck_20261206_agent").glob("*"),
        ROOT / "audit_sixth_ten_national_public_2027_recheck_20261206_agent.json",
        *(ROOT / "raw" / "sixth_ten_national_public_2027_recheck_20261206_agent").glob("*"),
        ROOT / "audit_seventh_ten_national_public_2027_recheck_20261206_agent.json",
        *(ROOT / "raw" / "seventh_ten_national_public_2027_recheck_20261206_agent").glob("*"),
        ROOT / "audit_eighth_ten_national_public_2027_recheck_20261206_agent.json",
        *(ROOT / "raw" / "eighth_ten_national_public_2027_recheck_20261206_agent").glob("*"),
        ROOT / "audit_ninth_ten_national_public_2027_recheck_20261206_agent.json",
        *(ROOT / "raw" / "ninth_ten_national_public_2027_recheck_20261206_agent").glob("*"),
        ROOT / "audit_tenth_ten_national_public_2027_recheck_20261206_agent.json",
        *(ROOT / "raw" / "tenth_ten_national_public_2027_recheck_20261206_agent").glob("*"),
        ROOT / "audit_eleventh_ten_national_public_2027_recheck_20261206_agent.json",
        *(ROOT / "raw" / "eleventh_ten_national_public_2027_recheck_20261206_agent").glob("*"),
        ROOT / "audit_twelfth_ten_national_public_2027_recheck_20261206_agent.json",
        *(ROOT / "raw" / "twelfth_ten_national_public_2027_recheck_20261206_agent").glob("*"),
        ROOT / "audit_thirteenth_ten_national_public_2027_recheck_20261206_agent.json",
        *(ROOT / "raw" / "thirteenth_ten_national_public_2027_recheck_20261206_agent").glob("*"),
        ROOT / "audit_fourteenth_ten_national_public_2027_recheck_20261206_agent.json",
        *(ROOT / "raw" / "fourteenth_ten_national_public_2027_recheck_20261206_agent").glob("*"),
        ROOT / "audit_targeted_national_public_2027_recheck_20261206_agent.json",
        *(ROOT / "raw" / "targeted_national_public_2027_recheck_20261206_agent").glob("*"),
        ROOT / "audit_qnet_remaining_gap_20261206_qnet_next_batch.json",
        *(ROOT / "raw" / "qnet_remaining_gap_20261206_qnet_next_batch").glob("*"),
        ROOT / "audit_itt_2027_private_next_batch.json",
        *(ROOT / "raw" / "itt_2027_private_next_batch").glob("*"),
        ROOT / "audit_private_top_gap_20261206_private_next_batch.json",
        *(ROOT / "raw" / "private_top_gap_20261206_private_next_batch").glob("*"),
        ROOT / "audit_nile_ten_unverified_20261206_private_next_batch.json",
        *(ROOT / "raw" / "nile_ten_exact_20261206_private_next_batch").glob("*"),
        ROOT / "audit_private_diverse15_20261206_qnet_next_batch.json",
        *(ROOT / "raw" / "private_diverse15_20261206_qnet_next_batch").glob("*"),
        ROOT / "audit_private_additional15_20261206_qnet_next_batch.json",
        *(ROOT / "raw" / "private_additional15_20261206_qnet_next_batch").glob("*"),
        ROOT / "audit_coffee_ten_no_future_20261206_private_next_batch.json",
        *(ROOT / "raw" / "coffee_ten_no_future_20261206_private_next_batch").glob("*"),
        ROOT / "audit_nile_next_ten_20261206_private_next_batch.json",
        *(ROOT / "raw" / "nile_next_ten_20261206_private_next_batch").glob("*"),
        ROOT / "audit_private_remaining_ten_20261206_private_next_batch.json",
        *(ROOT / "raw" / "private_remaining_ten_20261206_private_next_batch").glob("*"),
        ROOT / "audit_bim_2027_threshold_20261206_private_next_batch.json",
        *(ROOT / "raw" / "bim_2027_threshold_20261206_private_next_batch").glob("*"),
        ROOT / "audit_kmaa_bodypainting_threshold_20261206_qnet_next_batch.json",
        *(ROOT / "raw" / "kmaa_bodypainting_2027_qnet_next_batch").glob("*"),
        ROOT / "audit_private_2027_makeup_chocolate_threshold_private_next_batch.json",
        *(ROOT / "raw" / "private_2027_makeup_chocolate_threshold_private_next_batch").glob("*"),
        ROOT / "audit_private_existing_threshold_20261206_agent.json",
        ROOT / "audit_private_threshold_holds_applied_20261206.json",
        *(ROOT / "raw" / "private_existing_threshold_20261206_agent").glob("*"),
        ROOT / "audit_private_saved_event_threshold_top15_20261206_private_next_batch.json",
        ROOT / "audit_private_top15_threshold_holds_applied_20261206.json",
        *(ROOT / "raw" / "private_saved_event_threshold_top15_20261206_private_next_batch").glob("*"),
        ROOT / "audit_gtq_ai_origin_practitioner_threshold_20261206_agent.json",
        ROOT / "audit_private_additional_threshold_holds_applied_20261206.json",
        *(ROOT / "raw" / "gtq_ai_origin_practitioner_threshold_20261206_agent").glob("*"),
        ROOT / "audit_public_unpublished_recheck_20261206.json",
        *(ROOT / "raw" / "public_unpublished_recheck_20261206").glob("*"),
        ROOT / "audit_busan_2027_local_public_exam_deferred_20261206_agent.json",
        ROOT / "raw" / "busan_2027_local_public_exam_20261206_agent.pdf",
        ROOT / "audit_youth_leader_grade3_abolition_2027_qnet_next_batch.json",
        ROOT / "raw" / "qnet_youth_grade3_abolished_2027_qnet_next_batch.html",
        ROOT / "audit_no_common_exam_next_20261206_child.json",
        *(ROOT / "raw" / "no_common_exam_next_20261206_child").glob("*"),
        ROOT / "audit_qnet_jmcd_source_identity_20261206_child.json",
        ROOT / "audit_it_priority_future_gap_20261206_child.json",
        ROOT / "raw" / "korcham_2027_always_notice.html",
        ROOT / "raw" / "qnet_catalog.xml",
        ROOT / "raw" / "qnet_schedule_xml_2026" / "9696.xml",
        ROOT / "audit_private_top15_no_future_20261206_private_high_agent.json",
        *(ROOT / "raw" / "private_top15_20261206_private_high_agent").glob("*"),
        ROOT / "audit_private_next15_no_future_20261206_private_high_agent.json",
        *(ROOT / "raw" / "private_next15_20261206_private_high_agent").glob("*"),
        ROOT / "audit_private_it_office_2027_recheck_20261206_child.json",
        ROOT / "audit_private_ten_official_recheck_20261206_child.json",
        ROOT / "audit_private_source_note_identity_corrections_20261206_private_high_agent.json",
        *(ROOT / "raw").glob("pqi_world_coffee_2015_000456_20261206_private_high_agent.html"),
        *(ROOT / "raw").glob("pqi_nano_abacus_2018_0011*_20261206_private_high_agent.html"),
        *(ROOT / "raw").glob("provider_hospital_online_P_*_20261206_private_high_agent.html"),
        ROOT / "audit_korean_teacher_review_2027_20261206_agent.json",
        *(ROOT / "raw" / "korean_teacher_review_2027_20261206_agent").glob("*"),
        ROOT / "audit_power_trader_2026_threshold_hold_20261206_agent.json",
        *(ROOT / "raw" / "power_trader_2026_threshold_20261206_agent").glob("*"),
        ROOT / "audit_private_it_office_future_gaps_20261206_child.json",
        ROOT / "audit_qnet_future_gaps_20261206_child.json",
        ROOT / "audit_high_priority_2027_no_future_recheck_20261206_agent.json",
        *(ROOT / "raw" / "high_priority_2027_recheck_20261206_agent").glob("*"),
        ROOT / "audit_ncook_cafe_barista_dec2026_private_high_agent.json",
        ROOT / "raw" / "ncook_home_20261206_private_high_agent.html",
        ROOT / "raw" / "ncook_schedule_20261206_private_high_agent.html",
        ROOT / "raw" / "ncook_registration_20261206_private_high_agent.html",
        ROOT / "raw" / "pqi_cafe_barista_2012_1118_20261206_private_high_agent.html",
        ROOT / "raw" / "pqi_cafe_barista_2026_008501_20261206_private_high_agent.html",
        ROOT / "audit_bookplays_no_exam_20261206_private_high_agent.json",
        *(ROOT / "raw").glob("bookplays_*_20261206_private_high_agent.html"),
        ROOT / "audit_pqi_73_no_future_schedule_fields_20261206_private_high_agent.json",
        ROOT / "audit_kofa_kservicecs_no_future_20261206_private_high_agent.json",
        *(ROOT / "raw").glob("kofa_*_20261206_private_high_agent.html"),
        *(ROOT / "raw").glob("kservicecs_*_20261206_private_high_agent.html"),
        ROOT / "dataq_2027_notice_manifest.json",
        ROOT / "audit_dataq_2027_notice.json",
        ROOT / "audit_kcg_lifeguard_2026_2027.json",
        ROOT / "audit_kdima_dec2026_registration.json",
        ROOT / "audit_kdima_dental_2027.json",
        ROOT / "audit_origami_master_81_20261203.json",
        ROOT / "audit_kocla_2027_q1.json",
        ROOT / "audit_pct_2026_december.json",
        ROOT / "audit_kstqb_2027.json",
        ROOT / "audit_kofia_2027_20261203.json",
        ROOT / "audit_etest_2026_december.json",
        ROOT / "audit_klata_writing_2027.json",
        ROOT / "audit_tokl_dec2026.json",
        ROOT / "audit_kie_pc_master_2026_december.json",
        ROOT / "audit_kkf_groomer_dec03_additions.json",
        ROOT / "audit_kie_privacy_2026_2027.json",
        ROOT / "audit_namudr_tree_doctor_2027.json",
        ROOT / "audit_aide_2026_2027.json",
        ROOT / "audit_kkf_other_dec2026.json",
        ROOT / "audit_kie_cs_december_2026.json",
        ROOT / "audit_kpc_2026_december_remaining.json",
        ROOT / "audit_aice_2027_announcement.json",
        ROOT / "audit_teps_2027_20261203.json",
        ROOT / "audit_mpm_civil_service_2027.json",
        ROOT / "audit_youth_worker_grade2_2027.json",
        ROOT / "audit_architect_exam_2027.json",
        ROOT / "audit_csk_cpt_december_2026.json",
        ROOT / "audit_fda_unpublished_2027_20261204.json",
        ROOT / "audit_seaman_gangneung_2026_dec.json",
        ROOT / "audit_ma_music_dec2026_20261204.json",
        ROOT / "audit_ged_2027_unpublished_20261204.json",
        ROOT / "audit_seaman_safety_manager_2026_round3.json",
        ROOT / "audit_knou_konula_2027.json",
        ROOT / "audit_energy_kspo_results_2026.json",
        ROOT / "audit_btf_edujikim_2026_dec12_agent.json",
        ROOT / "audit_bcdm_2026_dec14_results.json",
        ROOT / "audit_kaim_hanja_2026_round4.json",
        ROOT / "audit_kait_2026_dec19.json",
        ROOT / "audit_kait_ai_common_2026_dec_agent.json",
        ROOT / "audit_tokl_jan2027_20261206_agent.json",
        ROOT / "audit_scourt_law_scrivener_2026_result.json",
        ROOT / "audit_kcha_2026_certificate_issuance_agent.json",
        ROOT / "audit_aiot_2026_dec13.json",
        ROOT / "audit_hanja114_2026_result.json",
        ROOT / "audit_kspo_sports_2026_grades.json",
        ROOT / "audit_horsepia_2027_unpublished_20261205.json",
        ROOT / "audit_kuksiwon_hygienist_2026_result.json",
        ROOT / "audit_kca_2026_dec18_results.json",
        ROOT / "audit_eomun_hanja_2026_nov_results.json",
        ROOT / "audit_klata_writing_2026_round122_result.json",
        ROOT / "audit_kbs_korean_2026_round94.json",
        ROOT / "audit_qnet_water_grade3_special_2027.json",
        ROOT / "audit_economics_tests_2026_dec.json",
        ROOT / "audit_samil_2026_round8.json",
        ROOT / "audit_private_sixth10_20261205_agent.json",
        ROOT / "audit_private_seventh10_20261205_agent.json",
        ROOT / "audit_private_eighth10_20261205_agent.json",
        ROOT / "audit_national_high_demand_no_new_date_20261205.json",
        ROOT / "audit_kacta_2026_dec.json",
        ROOT / "audit_at_2026_round95.json",
        ROOT / "audit_kpc_2026_yearend_results.json",
        ROOT / "audit_kpc_2026_design_it_results.json",
        ROOT / "audit_kpc_2026_dec_ai_it.json",
        ROOT / "audit_icqa_2026_nov29_results.json",
        ROOT / "audit_ifpk_afpk_round95_result_2026.json",
        ROOT / "audit_icba_no_future_exam_20261206_agent.json",
        ROOT / "audit_forensic_2026_dec_agent.json",
        ROOT / "audit_nahs_hacking_2026_dec_agent.json",
        ROOT / "audit_health_prosthetics_result_fix_20261206.json",
        ROOT / "audit_national_empty_2026_20261206_agent.json",
        ROOT / "audit_national_six_no_future_notes_20261206_agent.json",
        ROOT / "audit_kcha_health_insurance_2026_history_agent.json",
        ROOT / "audit_finance_private_2027_recheck_agent.json",
        ROOT / "audit_kita_trade_2026_65_66_agent.json",
        ROOT / "audit_icqa_network_2026_history_it_agent.json",
        ROOT / "audit_nia_auditor_2027_recheck_20261206_it_agent.json",
        ROOT / "audit_national_zero_event_2026_20261206_agent.json",
        ROOT / "audit_icqa_pc_2026_history_it_agent.json",
        ROOT / "audit_kuksiwon_hygienist_2027_unpublished_20261206_root.json",
        ROOT / "audit_customs_bonded_2027_unpublished_20261206_agent.json",
        ROOT / "audit_cppg_2026_round47_48_it_agent.json",
        ROOT / "audit_clinical_dietitian_exam_2026_20261206_agent.json",
        ROOT / "audit_clinical_dietitian_2027_unpublished_20261206_agent.json",
        ROOT / "audit_ctce_adt_2026_result_agent.json",
        ROOT / "audit_records_manager_exam_2026_20261206_agent.json",
        ROOT / "audit_records_manager_2027_unpublished_20261206_agent.json",
        ROOT / "audit_nia_auditor_2026_20261206_it_agent.json",
        ROOT / "audit_housing_manager_relation_20261206_agent.json",
        ROOT / "audit_icqa_video_information_2026_gap_agent.json",
        ROOT / "audit_kpga_park_golf_grade1_2026_private_high_agent.json",
        ROOT / "audit_kcha_hospital_admin_2026_private_high_agent.json",
        ROOT / "audit_maritime_radio_operator_2026_20261206_agent.json",
        ROOT / "audit_qia_vet_2027_registration_20261206_child.json",
        ROOT / "audit_kotsa_traffic_2026_fields_20261206_child.json",
        ROOT / "audit_technical_trader_held_20261206_agent.json",
        ROOT / "audit_technical_trader_retest_2026_20261206_agent.json",
        ROOT / "audit_kcg_boat_2026_fields_20261206_child.json",
        ROOT / "audit_kkf_round120_groomer_result_2026_private_high_agent.json",
        ROOT / "audit_private_2027_publication_state_20261206_private_high_agent.json",
        ROOT / "audit_qnet_11_no_future_20261205.json",
        ROOT / "audit_cbaw_coffee_future_20261206_agent.json",
        ROOT / "audit_cbaw_result_publication_20261206_agent.json",
        ROOT / "audit_hufs_flex_2027_six_agent.json",
        ROOT / "audit_koas_hospital_202612_agent.json",
        ROOT / "audit_koas_cs_instructor_202612_agent.json",
        ROOT / "audit_miraepass_on_demand_20261206.json",
        ROOT / "audit_national_stage_healing_unpublished_20261206.json",
        ROOT / "audit_public_unpublished_recheck_20261206.json",
        ROOT / "audit_national_professional_2027_gap_recheck_20261206.json",
        ROOT / "audit_seaman_aquatic_2027_result.json",
        ROOT / "audit_private_ninth10_20261206_agent.json",
        ROOT / "audit_national_kpc_unpublished_20261205.json",
        ROOT / "audit_private_fourth10_20261205_agent.json",
        ROOT / "audit_private_fifth10_20261205_agent.json",
        ROOT / "audit_pqi_acquisition_2025.json",
        ROOT / "audit_kkf_cumulative_2024_2025.json",
        ROOT / "audit_kyopyeong_hospital_dec2026.json",
        ROOT / "audit_kmaa_2027.json",
        ROOT / "raw" / "kdima_dental_2027_notice.html",
        ROOT / "raw" / "kdima_dental_2027_schedule.jpg",
        ROOT / "raw" / "origami_master_81_20261203.html",
        ROOT / "raw" / "kocla_2027_q1_exam_20261203.html",
        ROOT / "raw" / "pct_2026_schedule_20261203.html",
        ROOT / "raw" / "kstqb_annual_2027_20261203.html",
        ROOT / "raw" / "kofia_annual_all_20261203.json",
        ROOT / "raw" / "etest_2026_official_home_20261203.html",
        ROOT / "raw" / "etest_2026_annual_official.jpg",
        ROOT / "raw" / "klata_2027_notice_20261203.html",
        ROOT / "raw" / "klata_2027_calendar_20261203.png",
        ROOT / "raw" / "tokl_dec2026_schedule_20261203.html",
        ROOT / "raw" / "kie_pc_master_2026_december_20261203.html",
        ROOT / "raw" / "kkf_groomer_applications_proxy_20261203.txt",
        ROOT / "raw" / "kie_privacy_schedule_20261203.html",
        ROOT / "raw" / "namudr_2027_exam_plan_20261201.pdf",
        ROOT / "raw" / "crowdworks_aide_schedule_20261203.json",
        ROOT / "raw" / "koraia_aide_schedule_20261203.html",
        ROOT / "raw" / "pqi_aide_acquisition_20261203.html",
        ROOT / "raw" / "kie_cs_leaders_2027_page.html",
        ROOT / "raw" / "kpc_exam_schedule_2026_live_20261203.html",
        ROOT / "raw" / "aice_2027_notice_17952.json",
        ROOT / "raw" / "aice_2027_notice_17952.jpg",
        ROOT / "raw" / "mpm_2027_civil_service_plan_20261105.pdf",
        ROOT / "raw" / "youth_worker_2027_grade2_notice_20261109.pdf",
        ROOT / "raw" / "architect_2027_official_20261204.pdf",
        ROOT / "raw" / "csk_cpt_registration_20261204.html",
        ROOT / "raw" / "csk_qualification_register_20261204.html",
        ROOT / "raw" / "kicpa_fda_home_20261204.html",
        ROOT / "raw" / "kicpa_fda_schedule_20261204.html",
        ROOT / "raw" / "seaman_gangneung_2026_dec_31_32_changed.pdf",
        ROOT / "raw" / "seaman_safety_manager_2026_round3_notice.pdf",
        ROOT / "raw" / "seaman_2027_aquatic_disease_exam_notice.pdf",
        ROOT / "raw" / "seaman_safety_manager_2026_round3_notice.html",
        ROOT / "raw" / "knou_konula_2027.html",
        ROOT / "raw" / "knou_konula_2027_calendar.pdf",
        ROOT / "raw" / "national_professional_results_2026_energy.html",
        ROOT / "raw" / "national_professional_results_2026_kspo.html",
        ROOT / "raw" / "btf_issuer_home_20261204_agent.html",
        ROOT / "raw" / "btf_edujikim_summary_20261204_agent.html",
        ROOT / "raw" / "btf_edujikim_schedule_20261204_agent.html",
        *(ROOT / "raw" / f"btf_edujikim_course_search_12th_page{page}_20261204_agent.html"
          for page in range(1, 5)),
        ROOT / "raw" / "bcdm_2026_dec14_listing.html",
        ROOT / "raw" / "bcdm_2026_dec14_practice.html",
        ROOT / "raw" / "bcdm_2026_dec14_accreditation.html",
        ROOT / "raw" / "kaim_hanja_2026_round4.html",
        ROOT / "raw" / "kait_2026_dec19_ai.html",
        ROOT / "raw" / "kait_2027_official_schedule_20261206_agent.pdf",
        *(ROOT / "raw").glob("tokl_jan2027_*_20261206_agent.html"),
        ROOT / "raw" / "kait_2026_dec19_coding.html",
        ROOT / "raw" / "kait_2026_dec19_diat.html",
        ROOT / "raw" / "kait_2026_dec19_search_ads.html",
        ROOT / "raw" / "kait_2026_dec12_linux.html",
        *(ROOT / "raw" / f"scourt_law_scrivener_2026_32_{stage}{suffix}"
          for stage in ("plan", "amendment", "second")
          for suffix in (".html", ".hwp", "_parsed.html")),
        ROOT / "raw" / "kcha_2026_results_notice_20261205_agent.html",
        ROOT / "raw" / "kcha_2026_results_notice_image_20261204_agent.jpg",
        ROOT / "raw" / "kcha_2026_exam_issuer_direct_20261205_agent.pdf",
        ROOT / "raw" / "kcha_2026_health_insurance_issuer_direct_20261205_agent.pdf",
        ROOT / "raw" / "kcha_2026_exam_issuer_notice_university_mirror_20261125.pdf",
        ROOT / "raw" / "kita_trade_2026_65_66_official_agent.json",
        ROOT / "raw" / "icqa_network_2026_20261206_it_agent.html",
        ROOT / "raw" / "nia_auditor_notice_list_20261206_it_agent.html",
        ROOT / "raw" / "ntok_stage_exam_calendar_2026_20261206_agent.html",
        ROOT / "raw" / "ntok_stage_output_stats_2025_20261206_agent.html",
        ROOT / "raw" / "ntok_stage_70years_holder_2018_20261206_agent.pdf",
        ROOT / "raw" / "customs_bonded_exam_notice_2026_20261206_agent.hwp",
        ROOT / "raw" / "customs_bonded_exam_notice_2026_20261206_agent.html",
        ROOT / "raw" / "customs_bonded_result_2026_20261206_agent.html",
        ROOT / "raw" / "icqa_pc_2026_20261206_it_agent.html",
        ROOT / "raw" / "icqa_pc_1_pqi_20261206.html",
        ROOT / "raw" / "kuksiwon_hygienist_current_20261206_root.html",
        ROOT / "raw" / "customs_bonded_notice_search_20261206_agent.html",
        ROOT / "raw" / "cppg_2026_calendar_20261206_it_agent.html",
        ROOT / "raw" / "cppg_2026_round47_20261206_it_agent.html",
        ROOT / "raw" / "cppg_2026_round48_20261206_it_agent.html",
        ROOT / "raw" / "cppg_pqi_2010_0516_20261206_it_agent.html",
        ROOT / "raw" / "kidee_clinical_dietitian_exam_2026_20261206_agent.pdf",
        ROOT / "raw" / "mohw_clinical_dietitian_holders_2017_20261206_agent.pdf",
        ROOT / "raw" / "kidee_clinical_dietitian_schedule_20261206_agent.html",
        ROOT / "raw" / "kidee_clinical_dietitian_notice_2027_search_20261206_agent.html",
        ROOT / "raw" / "kidee_clinical_dietitian_notice_round16_search_20261206_agent.html",
        ROOT / "raw" / "ctce_2026_annual_result_agent.html",
        ROOT / "raw" / "ctce_adt_2026_2604_notice.html",
        ROOT / "raw" / "archives_records_exam_2026_plan_20261206_agent.pdf",
        ROOT / "raw" / "archives_records_qualified_2019_20261206_agent.pdf",
        ROOT / "raw" / "mois_records_exam_result_2026_20261206_agent.html",
        ROOT / "raw" / "archives_records_manager_schedule_20261206_agent.html",
        ROOT / "raw" / "nia_auditor_2026_notice_20261206_it_agent.pdf",
        ROOT / "raw" / "nia_auditor_2026_notice_20261206_it_agent.html",
        ROOT / "raw" / "nia_auditor_2019_875_20261206_it_agent.html",
        ROOT / "raw" / "mois_auditor_2017_793_20261206_it_agent.html",
        ROOT / "raw" / "pqi_auditor_2008_0506_20261206_it_agent.html",
        ROOT / "raw" / "law_housing_manager_article67_20261206_agent.html",
        ROOT / "raw" / "law_housing_manager_decree73_20261206_agent.html",
        ROOT / "raw" / "qnet_housing_manager_assistant_detail_20261206_agent.html",
        ROOT / "raw" / "icqa_video_information_2026_20261206_gap_agent.html",
        ROOT / "raw" / "kpga_2026_grade1_announcement_20261206_private_high_agent.html",
        ROOT / "raw" / "kpga_2026_grade1_schedule_20261206_private_high_agent.pdf",
        ROOT / "raw" / "pqi_park_golf_2018_004718_20261206_private_high_agent.html",
        ROOT / "raw" / "kcha_2026_hospital_admin_issuer_direct_20261206_private_high_agent.pdf",
        ROOT / "raw" / "kcha_2026_hospital_admin_original_letter_20261206_private_high_agent.pdf",
        ROOT / "raw" / "kcha_2026_hospital_admin_result_notice_20261206_private_high_agent.html",
        ROOT / "raw" / "pqi_hospital_admin_2008_0033_20261206_private_high_agent.html",
        ROOT / "raw" / "kimft_seaman_schedule_2026_20261206_agent.html",
        ROOT / "raw" / "molit_maritime_license_holders_2024_20261206_agent.pdf",
        ROOT / "raw" / "molit_maritime_license_holders_2024_page_513_20261206_agent.txt",
        ROOT / "raw" / "qia_vet_2027_official_20261206_child.html",
        ROOT / "raw" / "qia_vet_2027_notice_20261206_child.pdf",
        ROOT / "raw" / "kotsa_traffic_safety_2026.pdf",
        ROOT / "raw" / "kotsa_traffic_safety_issuance_2002_2025_20261206_child.csv",
        *(ROOT / "raw").glob("kttaa_technical_trader_*_20261206_agent.*"),
        ROOT / "raw" / "kcg_boat_license_2026_notice.pdf",
        ROOT / "raw" / "kcg_boat_live_booking_20261206_child.html",
        ROOT / "raw" / "kcg_boat_live_written_20261206_child.html",
        ROOT / "raw" / "kcg_boat_acquirers_2018_press_20261206_child.html",
        ROOT / "raw" / "kkf_round120_groomer_result_notice_extract_20261206_private_high_agent.txt",
        ROOT / "raw" / "pqi_kkf_groomer_2008_0204_20261206_private_high_agent.html",
        ROOT / "raw" / "kita_international_trade_exam_20261206_private_high_agent.html",
        ROOT / "raw" / "kita_cert_notice_list_20261206_private_high_agent.json",
        ROOT / "raw" / "kaim_2026_hanja_exam_schedule_20261206_private_high_agent.html",
        ROOT / "raw" / "kaim_hanja_notice_board_20261206_private_high_agent.html",
        ROOT / "raw" / "hanja114_2026_exam_schedule_20261206_private_high_agent.html",
        *(ROOT / "raw" / "national_six_20261206_agent").glob("*"),
        ROOT / "raw" / "private_b_pqi_2008-0033_20261125.html",
        ROOT / "raw" / "private_b_pqi_2008-0389_20261125.html",
        ROOT / "raw" / "aiot_2026_dec13_schedule.html",
        ROOT / "raw" / "pqi_aiot_2026_iot.html",
        ROOT / "raw" / "pqi_aiot_2026_rfid.html",
        ROOT / "raw" / "hanja114_exam_calendar_20261205.html",
        ROOT / "raw" / "kspo_sports_psc1_2026_20261205.html",
        ROOT / "raw" / "kspo_sports_dsc1_2026_20261205.html",
        ROOT / "raw" / "horsepia_schedule_20261205.html",
        ROOT / "raw" / "horsepia_exam_list_20261205.html",
        ROOT / "raw" / "kuksiwon_hygienist_2026_20261205.html",
        ROOT / "raw" / "kca_2026_ict_plan_official_university_mirror.pdf",
        ROOT / "raw" / "kca_2026_acquisition_stats_page.html",
        ROOT / "raw" / "hrdkorea_2025_national_technical_statistics_yearbook.pdf",
        *(ROOT / "raw" / f"kca_2026_acquisition_stats_{name}.json"
          for name in ("security", "information", "wireless")),
        ROOT / "raw" / "eomun_hanja_regular_schedule_20261205.html",
        ROOT / "raw" / "eomun_hanja_occasional_schedule_20261205.html",
        ROOT / "raw" / "klata_writing_2026_round122_exam_20261205.html",
        ROOT / "raw" / "klata_writing_2026_round122_result_20261205.html",
        ROOT / "raw" / "pqi_klata_writing_20261205.html",
        ROOT / "raw" / "kbs_korean_2026_round94_round_20261205.html",
        ROOT / "raw" / "kbs_korean_2026_round94_notice_20261205.html",
        ROOT / "raw" / "kbs_korean_2026_round94_pqi_20261205.html",
        ROOT / "raw" / "qnet_2027_water_manager_official_2026_187.pdf",
        *(ROOT / "raw").glob("economics_2026_dec_*_20261205.html"),
        *(ROOT / "raw").glob("samil_2026_round8_*_20261205.*"),
        *(ROOT / "raw").glob("private_sixth10_*.html"),
        *(ROOT / "raw").glob("private_seventh10_*"),
        *(ROOT / "raw").glob("private_eighth10_*_20261205_agent.html"),
        *(ROOT / "raw").glob("kacta_2026_dec_*"),
        *(ROOT / "raw").glob("kicpa_at_2026_round95_*"),
        *(ROOT / "raw").glob("kpc_2026_final_results_*_20261206.html"),
        *(ROOT / "raw").glob("kpc_2026_more_yearend_*_20261206.html"),
        ROOT / "raw" / "kpc_gtq_ai_pqi_20261206.html",
        ROOT / "raw" / "kpc_aibt_pqi_20261206.html",
        *(ROOT / "raw").glob("icqa_*_20261206.html"),
        ROOT / "raw" / "ifpk_afpk_round95_20261206.html",
        ROOT / "raw" / "ifpk_afpk_pqi_20261206.html",
        *(ROOT / "raw").glob("icba_*_20261206_agent.html"),
        *(ROOT / "raw").glob("forensic_*_20261206_agent.*"),
        *(ROOT / "raw").glob("nahs_hacking_*_20261206_agent.html"),
        ROOT / "raw" / "health_exam_schedule.csv",
        *(ROOT / "raw" / "health_prosthetics_result_recheck_20261206").glob("*.html"),
        *(ROOT / "raw").glob("*_20261206_national_agent.*"),
        *(ROOT / "raw" / "qnet_11_no_future_20261205").glob("*.html"),
        *(ROOT / "raw").glob("cbaw_coffee_*_20261206_agent.html"),
        ROOT / "raw" / "cbaw_faq_result_timing_20261206_agent.html",
        *(ROOT / "raw").glob("hufs_flex_*_20261206_agent.html"),
        *(ROOT / "raw").glob("koas_hospital_*_20261206_agent.html"),
        ROOT / "raw" / "koas_pqi_2008_0047_20261206_agent.html",
        *(ROOT / "raw").glob("koas_cs_instructor_*_20261206_agent.html"),
        ROOT / "raw" / "koas_pqi_2013_0381_20261206_agent.html",
        *(ROOT / "raw").glob("miraepass_*_20261206.html"),
        *(ROOT / "raw" / "national_gap_20261206").glob("*.html"),
        *(ROOT / "raw" / "public_unpublished_recheck_20261206").glob("*.html"),
        *(ROOT / "raw").glob("private_ninth10_*_20261206_agent.*"),
        *(ROOT / "raw").glob("private_fourth10_*.html"),
        *(ROOT / "raw").glob("private_fifth10_*.html"),
        ROOT / "raw" / "pqi_kait_2026_dec19_ai_common.html",
        ROOT / "raw" / "pqi_kait_2026_dec19_ai_prompt.html",
        ROOT / "raw" / "pqi_kait_2026_dec19_ai_programming.html",
        ROOT / "raw" / "pqi_kait_2026_dec19_ai_service.html",
        *(ROOT / "raw" / "nonit_public_gap_batch1_20261204" / name
          for name in (
              "ged_incheon_notices.html",
              "ged_chungbuk_notices.html",
              "ged_incheon_2027_content_plan.html",
              "ged_chungbuk_2027_content_pdf.pdf",
          )),
        *(ROOT / "raw" / "nonit_private_gap_batch2_20261204" / name
          for name in (
              "piano_dec2026_notice.html",
              "piano_dec2026_1.jpg",
              "piano_dec2026_2.jpg",
              "piano_qualification_info.html",
              "piano_dec2026_application.hwp",
              "piano_dec2026_application.html",
          )),
        *(ROOT / "raw" / f"kkf_{name}_statistics_proxy_20261203.txt"
          for name in ("handler", "trainer", "companion")),
        ROOT / "raw" / "kyopyeong_hospital_accompany_dec2026_20261203.html",
        ROOT / "raw" / "kmaa_2027_calendar_20261203.html",
        ROOT / "raw" / "pqi_kmaa_stage_2_20261203.html",
        ROOT / "raw" / "pqi_kmaa_broadcast_20261203.html",
        *(ROOT / "raw" / filename for filename in (
            "teps_teps_identity_proxy_20261203.txt",
            "teps_speaking_identity_proxy_20261203.txt",
            "teps_snult_identity_proxy_20261203.txt",
            "teps_mobile_schedule_proxy_20261203.txt",
            "teps_current_registration_proxy_20261203.txt",
            "teps_2027_schedule_proxy_20261203.txt",
        )),
        *(ROOT / "raw" / f"kkf_test_apply_t{tab}_20261203.txt" for tab in range(2, 7)),
        ROOT / "quality_issues.json",
    }
    mapping = {path: path.relative_to(ROOT) for path in roots | web_files | others}
    mapping[ROOT / "Dockerfile.runtime"] = Path("Dockerfile")
    for path in mapping:
        if not path.is_file() or not path.resolve().is_relative_to(ROOT):
            raise ValueError(f"Release file missing or outside project: {path}")
    return mapping


def validate_audits(catalog_counts: dict) -> None:
    day = datetime.now(KST).date().isoformat()
    coverage = json.loads((ROOT / "schedule_coverage_audit.json").read_text(encoding="utf-8"))
    explanations = json.loads((ROOT / "audit_schedule_explanations_20261125.json").read_text(
        encoding="utf-8"
    ))
    quality = json.loads((ROOT / "quality_issues.json").read_text(encoding="utf-8"))
    pqi_links = json.loads((ROOT / "audit_pqi_detail_links.json").read_text(encoding="utf-8"))
    private_grades = json.loads(
        (ROOT / "audit_private_grade_lower_bounds_20261207.json").read_text(encoding="utf-8")
    )
    for filename, report, time_field in (
        ("schedule_coverage_audit.json", coverage, "as_of_kst"),
        ("audit_schedule_explanations_20261125.json", explanations, "as_of_kst"),
        ("quality_issues.json", quality, "generated_at_kst"),
        ("audit_pqi_detail_links.json", pqi_links, "checked_at_kst"),
    ):
        if str(report.get(time_field, ""))[:10] != day:
            raise ValueError(f"Refresh the release audit before packaging: {filename}")
    recalculated = current_coverage()
    if (coverage.get("visible_items") != catalog_counts["searchable_qualification_rows"]
            or coverage.get("by_source_scope") != recalculated["by_source_scope"]):
        raise ValueError("Coverage audit no longer matches the catalog")
    if sum(group.get("visible", 0) for group in explanations["by_scope"].values()) != coverage["visible_items"]:
        raise ValueError("Schedule explanation audit no longer matches the catalog")
    if (pqi_links.get("current_registrations") != catalog_counts["exact_private_registration_links"]
            or pqi_links.get("database_identity_mismatches") != 0
            or pqi_links.get("output_sha256") != sha256(ROOT / "pqi_detail_links.json")
            or pqi_links.get("snapshot_sha256") != server.PQI_DETAIL_LINKS["snapshot_sha256"]):
        raise ValueError("PQI direct-link audit no longer matches the catalog or link map")
    entries = private_grades.get("entries", [])
    if not private_grades.get("applied") or private_grades.get("candidate_count") != len(entries):
        raise ValueError("Private grade lower-bound audit was not applied")
    with closing(sqlite3.connect(ROOT / "catalog.sqlite3")) as connection:
        for entry in entries:
            saved = connection.execute(
                "SELECT lower_bound_count,period_end_year,source_url,source_sha256,verdict "
                "FROM qualification_acquisition_evidence WHERE qualification_id=?",
                (entry["qualification_id"],),
            ).fetchone()
            if saved != (
                entry["lower_bound_count"], entry["period_end_year"],
                entry["source_url"], entry["source_sha256"], "over_1000_verified",
            ):
                raise ValueError(f"Private acquisition proof changed: {entry['qualification_id']}")
            raw = gzip.decompress((ROOT / entry["raw_path"]).read_bytes())
            if hashlib.sha256(raw).hexdigest() != entry["source_sha256"]:
                raise ValueError(f"Private PQI snapshot changed: {entry['qualification_id']}")


def build() -> tuple[Path, Path]:
    catalog = ROOT / "catalog.sqlite3"
    counts = validate_catalog(catalog)
    validate_audits(counts)
    mapping = required_files()
    DIST.mkdir(exist_ok=True)
    label = datetime.now(KST).strftime("%Y%m%d-%H%M%S")
    bundle = DIST / f"qualifications-web-{label}-{uuid.uuid4().hex[:6]}"
    bundle.mkdir()
    for source, relative in mapping.items():
        target = bundle / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, target)
    with closing(sqlite3.connect(f"file:{catalog.as_posix()}?mode=ro", uri=True)) as source:
        with closing(sqlite3.connect(bundle / "catalog.sqlite3")) as target:
            source.backup(target)
    validate_catalog(bundle / "catalog.sqlite3")
    files = {
        path.relative_to(bundle).as_posix(): {"sha256": sha256(path), "bytes": path.stat().st_size}
        for path in sorted(bundle.rglob("*")) if path.is_file()
    }
    manifest = {
        "created_at_kst": datetime.now(KST).isoformat(timespec="seconds"),
        "catalog": counts,
        "files": files,
        "runtime_key_required": "DATA_GO_KR_SERVICE_KEY",
        "note": "Published dates only; see schedule_coverage_audit.json for missing schedules.",
    }
    (bundle / "release_manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    archive = bundle.with_suffix(".zip")
    with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_DEFLATED,
                         compresslevel=6, allowZip64=True) as output:
        for path in sorted(bundle.rglob("*")):
            if path.is_file():
                output.write(path, arcname=(Path(bundle.name) / path.relative_to(bundle)).as_posix())
    return bundle, archive


if __name__ == "__main__":
    folder, zip_path = build()
    print(json.dumps({"folder": str(folder), "zip": str(zip_path),
                      "zip_bytes": zip_path.stat().st_size}, ensure_ascii=False))
