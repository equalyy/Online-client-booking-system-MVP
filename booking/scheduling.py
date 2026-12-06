import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta

from .formatting import FINAL_STATUSES, MOSCOW, day_bounds, now_local, parse_time, utc_text
from .storage import get_db, write_transaction


SLOT_STEP = timedelta(minutes=30)


class BookingError(ValueError):
    def __init__(self, field, message):
        super().__init__(message)
        self.field = field


@dataclass(frozen=True)
class Slot:
    start: datetime
    available: bool

    @property
    def label(self):
        return self.start.strftime("%H:%M")


def get_booking(booking_id):
    return get_db().execute(
        """
        SELECT b.*, s.name AS service_name, sp.name AS specialist_name
        FROM bookings b
        JOIN services s ON s.id = b.service_id
        JOIN specialists sp ON sp.id = b.specialist_id
        WHERE b.id = ?
        """,
        (booking_id,),
    ).fetchone()


def is_active_specialist(specialist_id):
    return get_db().execute(
        "SELECT id, name FROM specialists WHERE id = ? AND active = 1", (specialist_id,)
    ).fetchone()


def overlaps(start, end, other_start, other_end):
    return start < other_end and end > other_start


def day_slots(service, specialist_id, day, now):
    db = get_db()
    windows = db.execute(
        """
        SELECT start_time, end_time FROM availability
        WHERE specialist_id = ? AND work_date = ?
        ORDER BY start_time
        """,
        (specialist_id, day.isoformat()),
    ).fetchall()
    if not windows:
        return []

    day_start, day_end = day_bounds(day)
    occupied = db.execute(
        """
        SELECT starts_at, ends_at FROM bookings
        WHERE specialist_id = ? AND status <> 'cancelled'
          AND starts_at < ? AND ends_at > ?
        """,
        (specialist_id, day_end, day_start),
    ).fetchall()
    length = timedelta(minutes=service["duration_minutes"])
    starts = set()
    for window in windows:
        start = datetime.combine(day, parse_time(window["start_time"]), MOSCOW)
        end = datetime.combine(day, parse_time(window["end_time"]), MOSCOW)
        while start + length <= end:
            starts.add(start)
            start += SLOT_STEP

    slots = []
    for start in sorted(starts):
        start_text, end_text = utc_text(start), utc_text(start + length)
        available = start >= now and not any(
            overlaps(start_text, end_text, row["starts_at"], row["ends_at"])
            for row in occupied
        )
        slots.append(Slot(start, available))
    return slots


def create_booking(service_id, specialist_id, day, selected_time, name, phone):
    with write_transaction() as db:
        service = db.execute("SELECT * FROM services WHERE id = ?", (service_id,)).fetchone()
        if service is None:
            raise BookingError("service", "Услуга больше недоступна.")
        if is_active_specialist(specialist_id) is None:
            raise BookingError("specialist", "Специалист больше недоступен.")

        slots = day_slots(service, specialist_id, day, now_local())
        slot = next((slot for slot in slots if slot.label == selected_time), None)
        if slot is None or not slot.available:
            raise BookingError("time", "Это время уже недоступно. Выберите другой вариант.")

        end = slot.start + timedelta(minutes=service["duration_minutes"])
        return db.execute(
            """
            INSERT INTO bookings (
                service_id, specialist_id, starts_at, ends_at, price_kopecks,
                client_name, client_phone, cancellation_token
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                service_id, specialist_id, utc_text(slot.start), utc_text(end),
                service["price_kopecks"], name, phone, secrets.token_urlsafe(32),
            ),
        ).lastrowid


def cancellation_state(token):
    row = get_db().execute(
        "SELECT status FROM bookings WHERE cancellation_token = ?", (token,)
    ).fetchone()
    return row["status"] if row else None


def cancel_booking(token):
    with write_transaction() as db:
        changed = db.execute(
            """
            UPDATE bookings SET status = 'cancelled'
            WHERE cancellation_token = ? AND status = 'confirmed'
            """,
            (token,),
        ).rowcount
        return "cancelled" if changed else cancellation_state(token)


def change_status(booking_id, status):
    if status not in FINAL_STATUSES:
        raise BookingError("status", "Выберите один из доступных статусов.")
    with write_transaction() as db:
        return db.execute(
            "UPDATE bookings SET status = ? WHERE id = ? AND status = 'confirmed'",
            (status, booking_id),
        ).rowcount == 1
