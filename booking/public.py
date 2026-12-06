import re
from dataclasses import dataclass
from datetime import date

from flask import Blueprint, abort, flash, redirect, render_template, request, session, url_for

from .formatting import MAX_DAY, WEEKDAYS, local_day, now_local, parse_day, parse_time, positive_id
from .scheduling import (
    BookingError,
    cancel_booking,
    cancellation_state,
    create_booking,
    day_slots,
    get_booking,
    is_active_specialist,
)
from .storage import get_db


bp = Blueprint("public", __name__)


@dataclass(frozen=True)
class DayChoice:
    date: date
    weekday: str
    available: bool


@bp.get("/")
def index():
    db = get_db()
    services = db.execute("SELECT * FROM services ORDER BY id").fetchall()
    specialists = db.execute(
        "SELECT id, name FROM specialists WHERE active = 1 ORDER BY id"
    ).fetchall()
    service = selected_row(services, request.args.get("service"))
    specialist = selected_row(specialists, request.args.get("specialist"))
    now = now_local()
    today = now.date()
    day = parse_day(request.args.get("date"))
    if day is not None and day < today:
        day = None
    requested_week = parse_day(request.args.get("week"))
    week = max(today, requested_week or today)
    slot_cache = {}

    def slots_for(candidate):
        if not service or not specialist:
            return []
        if candidate not in slot_cache:
            slot_cache[candidate] = day_slots(service, specialist["id"], candidate, now)
        return slot_cache[candidate]

    if day is None and requested_week is None and service and specialist:
        future_days = db.execute(
            """
            SELECT DISTINCT work_date FROM availability
            WHERE specialist_id = ? AND work_date >= ?
            ORDER BY work_date
            """,
            (specialist["id"], today.isoformat()),
        )
        for row in future_days:
            candidate = parse_day(row["work_date"])
            if candidate and any(slot.available for slot in slots_for(candidate)):
                day = candidate
                break

    if day is not None and not week <= day <= local_day(week, 6):
        week = day
    week = min(week, local_day(MAX_DAY, -6))
    days = []
    for offset in range(7):
        candidate = local_day(week, offset)
        days.append(
            DayChoice(candidate, WEEKDAYS[candidate.weekday()], any(slot.available for slot in slots_for(candidate)))
        )
    day = day or next((choice.date for choice in days if choice.available), week)
    slots = slots_for(day)

    return render_template(
        "booking.html",
        services=services,
        specialists=specialists,
        service=service,
        specialist=specialist,
        days=days,
        day=day,
        week=week,
        previous_week=max(today, local_day(week, -7)) if week > today else None,
        next_week=min(local_day(MAX_DAY, -6), local_day(week, 7)) if week < local_day(MAX_DAY, -6) else None,
        slots=slots,
        first_free=next((slot.label for slot in slots if slot.available), None),
        free_count=sum(slot.available for slot in slots),
    )


def selected_row(rows, raw_id):
    selected = positive_id(raw_id)
    return next((row for row in rows if row["id"] == selected), rows[0] if rows else None)


@bp.route("/booking", methods=["GET", "POST"])
def contact():
    selection = request.form if request.method == "POST" else request.args
    service_id = positive_id(selection.get("service"))
    specialist_id = positive_id(selection.get("specialist"))
    day = parse_day(selection.get("date"))
    selected_time = selection.get("time", "")
    service = get_db().execute("SELECT * FROM services WHERE id = ?", (service_id,)).fetchone()
    specialist = is_active_specialist(specialist_id)

    if not (service and specialist and day and parse_time(selected_time)):
        flash("Выберите услугу, специалиста и свободное время.", "error")
        return redirect(url_for("public.index", _anchor="booking"))

    back = url_for("public.index", service=service_id, specialist=specialist_id, date=day, _anchor="booking")
    values = {"name": "", "phone": ""}
    errors = {}

    if request.method == "GET":
        if not any(slot.available and slot.label == selected_time for slot in day_slots(
            service, specialist_id, day, now_local()
        )):
            flash("Это время уже недоступно. Выберите другой вариант.", "error")
            return redirect(back)
    else:
        values = {field: request.form.get(field, "").strip() for field in values}
        if not 1 <= len(values["name"]) <= 100:
            errors["name"] = "Введите имя длиной от 1 до 100 символов."
        phone = values["phone"]
        if not re.fullmatch(r"\+?[0-9][0-9 ()-]{6,30}", phone) or not 7 <= sum(
            character.isascii() and character.isdigit() for character in phone
        ) <= 15:
            errors["phone"] = "Введите телефон с 7–15 цифрами, например +7 900 000-00-00."

        if not errors:
            try:
                booking_id = create_booking(
                    service_id, specialist_id, day, selected_time, values["name"], values["phone"]
                )
            except BookingError as error:
                errors[error.field] = str(error)
            else:
                session["confirmation_id"] = booking_id
                return redirect(url_for("public.confirmation"), code=303)

    selection_error = next((errors[field] for field in ("service", "specialist", "time") if field in errors), "")
    status = 409 if selection_error else 400 if errors else 200
    return render_template(
        "contact.html",
        service=service,
        specialist=specialist,
        day=day,
        selected_time=selected_time,
        values=values,
        errors=errors,
        selection_error=selection_error,
        back=back,
    ), status


@bp.get("/confirmation")
def confirmation():
    booking = get_booking(session.get("confirmation_id"))
    if booking is None:
        abort(404)
    return render_template("confirmation.html", booking=booking)


@bp.route("/cancel/<token>", methods=["GET", "POST"])
def cancel(token):
    if not re.fullmatch(r"[a-zA-Z0-9_-]{43}", token):
        abort(404)
    if request.method == "POST":
        status = cancel_booking(token)
        if status is None:
            abort(404)
        return redirect(url_for("public.cancel", token=token), code=303)

    status = cancellation_state(token)
    if status is None:
        abort(404)
    return render_template("cancel.html", status=status, token=token)
