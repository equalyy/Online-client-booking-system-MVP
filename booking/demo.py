import json
import secrets
from datetime import datetime, time, timedelta
from pathlib import Path

import click
from flask.cli import with_appcontext

from .formatting import MOSCOW, now_local, utc_text
from .storage import write_transaction


EXAMPLE_FILE = Path(__file__).resolve().parents[1] / "examples" / "demo.json"


def load_examples():
    with write_transaction() as db:
        if db.execute("SELECT 1 FROM metadata WHERE key = 'demo-v1'").fetchone():
            return "already_loaded"

        existing_data = db.execute(
            """
            SELECT EXISTS (SELECT 1 FROM services) OR EXISTS (SELECT 1 FROM specialists)
                OR EXISTS (SELECT 1 FROM availability) OR EXISTS (SELECT 1 FROM bookings)
            """
        ).fetchone()[0]
        if existing_data:
            return "database_not_empty"

        data = json.loads(EXAMPLE_FILE.read_text(encoding="utf-8"))
        now = now_local()
        today = now.date()
        service_ids = {
            key: db.execute(
                """
                INSERT INTO services (name, duration_minutes, price_kopecks)
                VALUES (:name, :duration_minutes, :price_kopecks)
                """,
                service,
            ).lastrowid
            for key, service in data["services"].items()
        }
        specialist_ids = {
            key: db.execute("INSERT INTO specialists (name) VALUES (?)", (name,)).lastrowid
            for key, name in data["specialists"].items()
        }

        availability = data["availability"]
        db.executemany(
            """
            INSERT INTO availability (specialist_id, work_date, start_time, end_time)
            VALUES (?, ?, ?, ?)
            """,
            (
                (specialist_ids[key], (today + timedelta(days=offset)).isoformat(), start, end)
                for key, (start, end) in availability["daily_hours"].items()
                for offset in range(availability["days"])
            ),
        )

        for booking in data["bookings"]:
            day = today + timedelta(days=booking["day_offset"])
            start = datetime.combine(day, time.fromisoformat(booking["time"]), MOSCOW)
            service = data["services"][booking["service"]]
            end = start + timedelta(minutes=service["duration_minutes"])
            status = booking["status"]
            if day == today and status == "confirmed" and end <= now:
                status = "completed"
            db.execute(
                """
                INSERT INTO bookings (
                    service_id, specialist_id, starts_at, ends_at, price_kopecks,
                    client_name, client_phone, status, cancellation_token
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    service_ids[booking["service"]], specialist_ids[booking["specialist"]],
                    utc_text(start), utc_text(end), service["price_kopecks"],
                    booking["client_name"], booking["client_phone"], status, secrets.token_urlsafe(32),
                ),
            )

        db.execute("INSERT INTO metadata (key) VALUES ('demo-v1')")
    return "loaded"


@click.command("seed-demo")
@with_appcontext
def seed_demo():
    """Загрузить учебные данные один раз в пустую базу."""
    result = load_examples()
    if result == "already_loaded":
        click.echo("Учебные данные уже были загружены.")
    elif result == "database_not_empty":
        raise click.ClickException("В базе уже есть данные. Используйте отдельную пустую базу для примеров.")
    else:
        click.echo("Учебные данные загружены из examples/demo.json.")
