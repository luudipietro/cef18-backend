"""Fechas en la hora del club. El servidor puede estar en UTC: la fecha de un cobro es la de Tucumán."""
from datetime import UTC, date, datetime, timedelta, timezone

ZONA = "America/Argentina/Tucuman"            # para PostgreSQL (func.timezone)
HORA_CLUB = timezone(timedelta(hours=-3), "ART")  # Argentina no usa horario de verano
MINIMA = datetime(2020, 1, 1, tzinfo=HORA_CLUB)


def ahora() -> datetime:
    return datetime.now(UTC)


def hoy_club() -> date:
    return ahora().astimezone(HORA_CLUB).date()


def a_hora_club(fecha_hora: datetime) -> datetime:
    """Una fecha sin zona horaria se interpreta como hora del club."""
    return fecha_hora.replace(tzinfo=HORA_CLUB) if fecha_hora.tzinfo is None else fecha_hora
