import secrets
from datetime import datetime, time, timedelta

import click
from flask.cli import with_appcontext

from .formatting import MOSCOW, now_local, utc_text
from .storage import write_transaction


SERVICES = (
    ("Стрижка", 60, 190000),
    ("Укладка", 30, 130000),
    ("Окрашивание", 120, 420000),
    ("Уход за волосами", 45, 170000),
)
SPECIALISTS = (
    ("Анна Маркова", "10:00", "18:00"),
    ("Дарья Лукина", "11:00", "19:00"),
    ("София Белова", "09:00", "17:00"),
)
# День относительно запуска, индекс услуги и специалиста, время в Москве, статус.
BOOKINGS = (
    (-6, 0, 0, 10, "completed"),
    (-5, 1, 1, 11, "completed"),
    (-4, 2, 1, 14, "completed"),
    (-3, 0, 2, 11, "no_show"),
    (-3, 3, 0, 14, "completed"),
    (-2, 0, 2, 13, "completed"),
    (-1, 2, 1, 12, "completed"),
    (-1, 3, 0, 12, "cancelled"),
    (0, 0, 0, 11, "confirmed"),
    (1, 1, 0, 15, "cancelled"),
    (2, 2, 1, 12, "confirmed"),
    (3, 3, 2, 11, "confirmed"),
)


@click.command("seed-demo")
@with_appcontext
def seed_demo():
    """Загрузить учебные данные один раз в пустую базу."""
    now = now_local()
    today = now.date()
    with write_transaction() as db:
        if db.execute("SELECT 1 FROM metadata WHERE key = 'demo-v1'").fetchone():
            click.echo("Учебные данные уже были загружены.")
            return

        existing_data = db.execute(
            """
            SELECT EXISTS (SELECT 1 FROM services) OR EXISTS (SELECT 1 FROM specialists)
                OR EXISTS (SELECT 1 FROM availability) OR EXISTS (SELECT 1 FROM bookings)
            """
        ).fetchone()[0]
        if existing_data:
            raise click.ClickException("В базе уже есть данные. Используйте отдельную пустую базу для примеров.")

        service_ids = [
            db.execute(
                "INSERT INTO services (name, duration_minutes, price_kopecks) VALUES (?, ?, ?)", service
            ).lastrowid
            for service in SERVICES
        ]
        specialist_ids = []
        for name, start, end in SPECIALISTS:
            specialist_id = db.execute("INSERT INTO specialists (name) VALUES (?)", (name,)).lastrowid
            specialist_ids.append(specialist_id)
            db.executemany(
                """
                INSERT INTO availability (specialist_id, work_date, start_time, end_time)
                VALUES (?, ?, ?, ?)
                """,
                ((specialist_id, (today + timedelta(days=offset)).isoformat(), start, end) for offset in range(7)),
            )

        for number, (offset, service, specialist, hour, status) in enumerate(BOOKINGS, 1):
            start = datetime.combine(today + timedelta(days=offset), time(hour), MOSCOW)
            _, duration, price = SERVICES[service]
            end = start + timedelta(minutes=duration)
            if offset == 0 and end <= now:
                status = "completed"
            db.execute(
                """
                INSERT INTO bookings (
                    service_id, specialist_id, starts_at, ends_at, price_kopecks,
                    client_name, client_phone, status, cancellation_token
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    service_ids[service], specialist_ids[specialist],
                    utc_text(start), utc_text(end),
                    price, f"Учебный клиент {number:02}", f"+7 000 000-{number:04}",
                    status, secrets.token_urlsafe(32),
                ),
            )

        db.execute("INSERT INTO metadata (key) VALUES ('demo-v1')")
    click.echo("Загружены 4 учебные услуги, 3 специалиста, 7 дней доступности и 12 записей.")
