"""The published '미운영' remark must survive fresh imports and DB updates."""

import json
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from build_catalog import ROOT, create_schema, import_professional, insert_source
from sync_professional_status import sync_status


class ProfessionalStatusTest(unittest.TestCase):
    def test_official_not_operating_remarks_survive_import_and_sync(self):
        source = next(
            item for item in json.loads((ROOT / "manifest.json").read_text(encoding="utf-8"))["datasets"]
            if item["slug"] == "national_professional"
        )
        with tempfile.TemporaryDirectory() as directory:
            database = Path(directory) / "catalog.sqlite3"
            with closing(sqlite3.connect(database)) as connection:
                with connection:
                    create_schema(connection)
                    insert_source(connection, source)
                    self.assertEqual(import_professional(connection, source), 212)
                    rows = connection.execute(
                        "SELECT name FROM qualification WHERE family='national_professional' "
                        "AND status='미운영' ORDER BY name"
                    ).fetchall()
                    self.assertEqual(len(rows), 6)
                    connection.execute(
                        "UPDATE qualification SET status=NULL WHERE family='national_professional'"
                    )

            self.assertEqual(sorted(sync_status(database)), sorted(name for (name,) in rows))
            with closing(sqlite3.connect(database)) as connection:
                self.assertEqual(
                    connection.execute(
                        "SELECT COUNT(*) FROM qualification WHERE family='national_professional' "
                        "AND status='미운영'"
                    ).fetchone()[0],
                    6,
                )


if __name__ == "__main__":
    unittest.main()
