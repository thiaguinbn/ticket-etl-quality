"""Demonstra uma carga e seu reprocessamento num banco temporário limpo."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory

from pipeline import run


def demonstrate():
    with TemporaryDirectory() as directory:
        database = Path(directory) / "demo.sqlite3"
        source = Path(__file__).with_name("sample_tickets.csv")
        first = run(source, database)
        second = run(source, database)
        assert first["inserted"] == 5 and first["skipped_identical"] == 1
        assert first["rejected"] == 4 and first["stored_tickets"] == 5
        assert second["inserted"] == 0 and second["skipped_identical"] == 6
        assert second["rejected"] == 4 and second["stored_tickets"] == 5
        assert first["channels"] == second["channels"]
        return {"first_run": first, "replay": second}


if __name__ == "__main__":
    print(json.dumps(demonstrate(), ensure_ascii=False, indent=2))
