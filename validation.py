"""Contrato explícito para snapshots de tickets fictícios."""

from datetime import datetime, timezone

COLUMNS = ("ticket_id", "opened_at", "channel", "status", "resolution_minutes")
CHANNELS = {"email", "chat", "whatsapp"}
STATUSES = {"open", "closed"}


def validate(row: dict) -> tuple:
    """Retorna uma tupla normalizada; ValueError identifica rejeição de contrato."""
    if set(row) != set(COLUMNS) or any(value is None for value in row.values()):
        raise ValueError("Quantidade de campos incompatível com o contrato")
    values = {key: value.strip() for key, value in row.items()}
    ticket_id = values["ticket_id"]
    if not ticket_id or len(ticket_id) > 80:
        raise ValueError("ticket_id vazio ou maior que 80 caracteres")
    try:
        opened = datetime.fromisoformat(values["opened_at"])
    except ValueError as error:
        raise ValueError("opened_at deve ser data/hora ISO 8601") from error
    if opened.tzinfo is None:
        raise ValueError("opened_at precisa de fuso horário")
    try:
        opened_at = opened.astimezone(timezone.utc).isoformat()
    except (ValueError, OverflowError) as error:
        raise ValueError("opened_at fora do intervalo suportado em UTC") from error
    channel, status = values["channel"].lower(), values["status"].lower()
    if channel not in CHANNELS:
        raise ValueError("channel deve ser email, chat ou whatsapp")
    if status not in STATUSES:
        raise ValueError("status deve ser open ou closed")
    raw_minutes = values["resolution_minutes"]
    if status == "open":
        if raw_minutes:
            raise ValueError("Ticket aberto não pode ter tempo de resolução")
        minutes = None
    else:
        if not raw_minutes.isascii() or not raw_minutes.isdecimal():
            raise ValueError("Ticket fechado exige minutos inteiros não negativos")
        if len(raw_minutes) > 9:
            raise ValueError("Tempo de resolução excede o limite de 9 dígitos")
        minutes = int(raw_minutes)
    return ticket_id, opened_at, channel, status, minutes
