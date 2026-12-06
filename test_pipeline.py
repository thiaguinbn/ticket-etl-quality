import csv
import hashlib
import json
import sqlite3
import subprocess
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from demo import demonstrate
from pipeline import DDL, run
from validation import COLUMNS, validate


def record(**changes):
    row = dict(zip(COLUMNS, ["T1", "2026-12-01T09:00:00-03:00", "chat", "closed", "30"]))
    row.update(changes)
    return row


class ContractTests(unittest.TestCase):
    def test_normalizes_case_spaces_and_utc(self):
        result = validate(record(channel=" CHAT "))
        self.assertEqual(result, ("T1", "2026-12-01T12:00:00+00:00", "chat", "closed", 30))

    def test_open_ticket_has_null_resolution(self):
        self.assertIsNone(validate(record(status="open", resolution_minutes=""))[-1])

    def test_zero_is_valid_resolution(self):
        self.assertEqual(validate(record(resolution_minutes="0"))[-1], 0)

    def test_invalid_fields_are_rejected(self):
        for changes in [dict(ticket_id=" "), dict(ticket_id="x" * 81),
                        dict(opened_at="2026-02-30T00:00:00Z"),
                        dict(opened_at="2026-12-01"), dict(channel="sms"),
                        dict(status="waiting"), dict(resolution_minutes="-1"),
                        dict(resolution_minutes="1.5"), dict(resolution_minutes="NaN"),
                        dict(resolution_minutes="1000000000"),
                        dict(resolution_minutes=""), dict(resolution_minutes="１２"),
                        dict(status="open", resolution_minutes="5")]:
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                validate(record(**changes))

    def test_missing_and_extra_columns_rejected(self):
        for row in [{"ticket_id": "T1"}, {**record(), None: ["extra"]},
                    {**record(), "channel": None}]:
            with self.subTest(row=row), self.assertRaises(ValueError):
                validate(row)


class PipelineTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.source = self.root / "source.csv"
        self.database = self.root / "tickets.sqlite3"

    def tearDown(self):
        self.temp.cleanup()

    def write_rows(self, rows):
        with self.source.open("w", encoding="utf-8", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=COLUMNS)
            writer.writeheader()
            writer.writerows(rows)

    def test_replay_preserves_counts_and_data(self):
        self.write_rows([record(), record(ticket_id="T2")])
        first = run(self.source, self.database)
        replay = run(self.source, self.database)
        self.assertEqual(first["inserted"], 2)
        self.assertEqual(replay["inserted"], 0)
        self.assertEqual(replay["skipped_identical"], 2)
        self.assertEqual(replay["stored_tickets"], 2)

    def test_conflict_does_not_overwrite_first_record(self):
        self.write_rows([record(), record(resolution_minutes="999")])
        result = run(self.source, self.database)
        self.assertEqual(result["inserted"], 1)
        self.assertEqual(result["rejected"], 1)
        self.assertEqual(result["channels"][0]["avg_resolution_minutes"], 30)

    def test_equivalent_timezones_are_identical(self):
        self.write_rows([record(), record(opened_at="2026-12-01T12:00:00Z")])
        self.assertEqual(run(self.source, self.database)["skipped_identical"], 1)

    def test_invalid_record_quarantined_and_other_record_loaded(self):
        self.write_rows([record(channel="bad"), record(ticket_id="T2")])
        result = run(self.source, self.database)
        self.assertEqual(result["inserted"], 1)
        self.assertEqual(result["quarantine"][0]["source_line_end"], 2)
        self.assertIn("channel", result["quarantine"][0]["reason"])

    def test_missing_and_extra_row_fields_quarantined(self):
        self.source.write_text(
            ",".join(COLUMNS) + "\nT1,2026-12-01T00:00:00Z,chat\n"
            "T2,2026-12-01T00:00:00Z,chat,open,,extra\n"
        )
        result = run(self.source, self.database)
        self.assertEqual(result["rejected"], 2)
        self.assertEqual(result["stored_tickets"], 0)

    def test_bad_header_fails_before_database_creation(self):
        for header in ["", "ticket_id,ticket_id", ",".join(reversed(COLUMNS))]:
            self.source.write_text(header)
            with self.subTest(header=header), self.assertRaises(ValueError):
                run(self.source, self.database)
            self.assertFalse(self.database.exists())

    def test_header_only_csv_is_valid_empty_batch(self):
        self.write_rows([])
        result = run(self.source, self.database)
        self.assertEqual(result["input_rows"], 0)
        self.assertEqual(result["channels"], [])

    def test_average_excludes_open_tickets(self):
        self.write_rows([record(), record(ticket_id="T2", status="open", resolution_minutes="")])
        result = run(self.source, self.database)
        self.assertEqual(result["channels"], [
            {"channel": "chat", "tickets": 2, "closed": 1, "avg_resolution_minutes": 30.0}
        ])

    def test_source_digest_matches_bytes(self):
        self.write_rows([record()])
        result = run(self.source, self.database)
        self.assertEqual(result["source_sha256"], hashlib.sha256(self.source.read_bytes()).hexdigest())

    def test_sql_metacharacters_are_stored_as_data(self):
        self.write_rows([record(ticket_id="'; DROP TABLE tickets;--")])
        self.assertEqual(run(self.source, self.database)["stored_tickets"], 1)

    def test_database_failure_rolls_back_entire_batch(self):
        with sqlite3.connect(self.database) as connection:
            connection.execute(DDL)
            connection.execute("CREATE TRIGGER stop BEFORE INSERT ON tickets "
                               "WHEN NEW.ticket_id='T2' BEGIN SELECT RAISE(ABORT,'test'); END")
        self.write_rows([record(), record(ticket_id="T2")])
        with self.assertRaises(sqlite3.IntegrityError):
            run(self.source, self.database)
        with sqlite3.connect(self.database) as connection:
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM tickets").fetchone()[0], 0)

    def test_malformed_csv_rolls_back(self):
        self.write_rows([record()])
        with self.source.open("a") as handle:
            handle.write('"unterminated')
        with self.assertRaises(csv.Error):
            run(self.source, self.database)
        with sqlite3.connect(self.database) as connection:
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM tickets").fetchone()[0], 0)

    def test_bom_accepted(self):
        self.write_rows([record()])
        self.source.write_bytes(b"\xef\xbb\xbf" + self.source.read_bytes())
        self.assertEqual(run(self.source, self.database)["inserted"], 1)

    def test_cli_writes_report(self):
        self.write_rows([record()])
        report = self.root / "report.json"
        result = subprocess.run([sys.executable, str(Path(__file__).with_name("pipeline.py")),
                                 str(self.source), "--database", str(self.database),
                                 "--report", str(report)], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(report.read_text())["inserted"], 1)

    def test_cli_rejects_overlapping_paths(self):
        self.write_rows([record()])
        original = self.source.read_bytes()
        result = subprocess.run([sys.executable, str(Path(__file__).with_name("pipeline.py")),
                                 str(self.source), "--report", str(self.source)], capture_output=True)
        self.assertEqual(result.returncode, 2)
        self.assertEqual(self.source.read_bytes(), original)

    def test_demo_assertions(self):
        result = demonstrate()
        self.assertEqual(result["first_run"]["stored_tickets"], 5)
        self.assertEqual(result["replay"]["inserted"], 0)


if __name__ == "__main__":
    unittest.main()
