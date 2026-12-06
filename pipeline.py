"""CSV -> validação -> SQLite; repetição idêntica é ignorada, conflito é rejeitado."""

import argparse
import csv
import hashlib
import io
import json
import sqlite3
from pathlib import Path

from validation import COLUMNS, validate

DDL = """
CREATE TABLE IF NOT EXISTS tickets (
    ticket_id TEXT PRIMARY KEY,
    opened_at TEXT NOT NULL,
    channel TEXT NOT NULL CHECK(channel IN ('email','chat','whatsapp')),
    status TEXT NOT NULL CHECK(status IN ('open','closed')),
    resolution_minutes INTEGER,
    CHECK ((status='open' AND resolution_minutes IS NULL) OR
           (status='closed' AND resolution_minutes IS NOT NULL AND resolution_minutes>=0))
)
"""


def run(source: Path, database: Path) -> dict:
    # Uma leitura fixa garante que hash e parser correspondam aos mesmos bytes.
    raw = source.read_bytes()
    reader = csv.DictReader(io.StringIO(raw.decode("utf-8-sig"), newline=""), strict=True)
    if reader.fieldnames != list(COLUMNS):
        raise ValueError("Cabeçalho precisa seguir exatamente: " + ",".join(COLUMNS))
    rejected = []
    total = inserted = skipped = 0
    database.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(database)
    try:
        connection.execute(DDL)
        with connection:
            for row in reader:
                total += 1
                # line_num é a linha física final; campos multilinha podem ocupar várias.
                try:
                    ticket = validate(row)
                    existing = connection.execute(
                        "SELECT ticket_id, opened_at, channel, status, resolution_minutes "
                        "FROM tickets WHERE ticket_id=?", (ticket[0],)
                    ).fetchone()
                    if existing is None:
                        connection.execute("INSERT INTO tickets VALUES (?, ?, ?, ?, ?)", ticket)
                        inserted += 1
                    elif existing == ticket:
                        skipped += 1
                    else:
                        raise ValueError("ticket_id existente com conteúdo diferente")
                except ValueError as error:
                    rejected.append({"source_line_end": reader.line_num,
                                     "reason": str(error), "row": row})
            channels = [dict(zip(("channel", "tickets", "closed", "avg_resolution_minutes"), r))
                        for r in connection.execute(
                            "SELECT channel, COUNT(*), SUM(status='closed'), "
                            "ROUND(AVG(resolution_minutes), 2) "
                            "FROM tickets GROUP BY channel ORDER BY channel"
                        )]
            stored = connection.execute("SELECT COUNT(*) FROM tickets").fetchone()[0]
    finally:
        connection.close()
    return {
        "source_sha256": hashlib.sha256(raw).hexdigest(),
        "input_rows": total, "inserted": inserted, "skipped_identical": skipped,
        "rejected": len(rejected), "stored_tickets": stored,
        "channels": channels, "quarantine": rejected,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("--database", type=Path, default=Path("output/tickets.sqlite3"))
    parser.add_argument("--report", type=Path, default=Path("output/report.json"))
    args = parser.parse_args()
    if args.source.resolve() in (args.database.resolve(), args.report.resolve()):
        parser.error("Entrada, banco e relatório precisam ter caminhos diferentes")
    if args.database.resolve() == args.report.resolve():
        parser.error("Banco e relatório precisam ter caminhos diferentes")
    result = run(args.source, args.database)
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({k: v for k, v in result.items() if k != "quarantine"}, indent=2))


if __name__ == "__main__":
    main()
