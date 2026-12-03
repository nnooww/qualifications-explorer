"""Check the MAFRA notice fields behind the saved next animal-health exam."""

import sqlite3
import unittest

import import_mafra_animal_health_2027 as animal


class MafraAnimalHealth2027Tests(unittest.TestCase):
    def test_pdf_dates_are_extracted_from_the_official_notice(self):
        self.assertEqual(animal.official_row(), {
            "exam_date": "2027-02-21",
            "registration_start": "2027-01-11",
            "registration_end": "2027-01-15",
            "result_date": "2027-02-26",
            "location": "킨텍스(KINTEX)제2전시장",
        })

    def test_catalog_has_one_source_linked_exam(self):
        with sqlite3.connect(animal.ROOT / "catalog.sqlite3") as connection:
            actual = connection.execute(
                "SELECT qualification_id, exam_start, registration_start, "
                "registration_end, result_date FROM exam_event WHERE source_id=?",
                (animal.SOURCE_ID,),
            ).fetchall()
        self.assertEqual(actual, [(
            "NP:동물보건사", "2027-02-21", "2027-01-11",
            "2027-01-15", "2027-02-26",
        )])


if __name__ == "__main__":
    unittest.main()
