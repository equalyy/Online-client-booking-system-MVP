import sqlite3
from collections import defaultdict

from flask import Blueprint, abort, current_app, flash, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash

from .formatting import (
    FINAL_STATUSES,
    STATUS_LABELS,
    day_bounds,
    from_utc,
    local_day,
    now_local,
    parse_day,
    parse_price,
    parse_time,
    positive_id,
)
from .scheduling import BookingError, change_status
from .storage import get_db


bp = Blueprint("admin", __name__, url_prefix="/admin")
CATALOG = {
    "services": ("Услуга", "Услугу"),
    "specialists": ("Специалист", "Специалиста"),
    "availability": ("Рабочий интервал", "Рабочий интервал"),
}


@bp.before_request
def admin_only():
    if request.endpoint == "admin.login" or session.get("admin") is True:
        return None
    if request.method != "GET":
        abort(403)
    return redirect(url_for("admin.login"))


@bp.route("/login", methods=["GET", "POST"])
def login():
    if session.get("admin") is True:
        return redirect(url_for("admin.calendar"))
    error = ""
    if request.method == "POST":
        password = request.form.get("password", "")
        if not 1 <= len(password) <= 128 or not check_password_hash(
            current_app.config["ADMIN_PASSWORD_HASH"], password
        ):
            error = "Неверный пароль администратора."
        else:
            session.clear()
            session["admin"] = True
            return redirect(url_for("admin.calendar"), code=303)
    return render_template("admin/login.html", error=error), 401 if error else 200


@bp.post("/logout")
def logout():
    session.clear()
    return redirect(url_for("public.index"), code=303)


@bp.get("/")
def calendar():
    today = now_local().date()
    people = all_specialists()
    filters = {
        "date": request.args.get("date", today.isoformat()),
        "specialist": request.args.get("specialist", ""),
        "status": request.args.get("status", ""),
    }
    errors = {}
    day = parse_day(filters["date"])
    specialist_id = positive_id(filters["specialist"])
    if day is None:
        errors["date"] = "Укажите корректную дату."
    if filters["specialist"] and specialist_id not in {person["id"] for person in people}:
        errors["specialist"] = "Выберите специалиста из списка."
    if filters["status"] and filters["status"] not in STATUS_LABELS:
        errors["status"] = "Выберите статус из списка."

    bookings = []
    if not errors:
        start, end = day_bounds(day)
        bookings = get_db().execute(
            """
            SELECT b.id, b.starts_at, b.ends_at, b.status, b.price_kopecks,
                   b.client_name, b.client_phone, s.name AS service, sp.name AS specialist
            FROM bookings b
            JOIN services s ON s.id = b.service_id
            JOIN specialists sp ON sp.id = b.specialist_id
            WHERE b.starts_at >= ? AND b.starts_at < ?
              AND (? IS NULL OR b.specialist_id = ?)
              AND (? = '' OR b.status = ?)
            ORDER BY b.starts_at, sp.name, b.id
            """,
            (start, end, specialist_id, specialist_id, filters["status"], filters["status"]),
        ).fetchall()

    return render_template(
        "admin/calendar.html", day=day or today, people=people, bookings=bookings,
        filters=filters, errors=errors, final_statuses=FINAL_STATUSES,
        previous_day=local_day(day or today, -1), next_day=local_day(day or today, 1),
    ), 400 if errors else 200


@bp.post("/bookings/<int:entry_id>/status")
def update_status(entry_id):
    if entry_id > 2**63 - 1:
        abort(404)
    try:
        changed = change_status(entry_id, request.form.get("new_status", ""))
    except BookingError as error:
        flash(str(error), "error")
    else:
        if changed:
            flash("Статус записи обновлён.", "success")
        else:
            flash("Запись уже закрыта или отсутствует.", "error")

    filters = {
        field: request.form[field]
        for field in ("date", "specialist", "status")
        if request.form.get(field)
    }
    return redirect(url_for("admin.calendar", **filters, _anchor=f"booking-{entry_id}"), code=303)


@bp.route("/services", methods=["GET", "POST"], defaults={"entry_id": None})
@bp.route("/services/<int:entry_id>", methods=["GET", "POST"])
def services(entry_id):
    db = get_db()
    entry = catalog_entry("services", entry_id) if entry_id is not None else None
    values = {"name": "", "duration": "", "price": ""}
    if entry:
        rubles, kopecks = divmod(entry["price_kopecks"], 100)
        values.update(name=entry["name"], duration=entry["duration_minutes"], price=f"{rubles},{kopecks:02}")
    errors = {}
    if request.method == "POST":
        values = posted_values(values)
        validate_name(values["name"], errors)
        duration = positive_id(values["duration"])
        price = parse_price(values["price"])
        if not duration or duration > 1439:
            errors["duration"] = "Укажите целое число минут от 1 до 1439."
        if price is None:
            errors["price"] = "Укажите цену в рублях, например 1500,50."
        if not errors:
            if entry:
                updated = db.execute(
                    "UPDATE services SET name = ?, duration_minutes = ?, price_kopecks = ? WHERE id = ?",
                    (values["name"], duration, price, entry_id),
                ).rowcount
                if not updated:
                    abort(404)
            else:
                db.execute(
                    "INSERT INTO services (name, duration_minutes, price_kopecks) VALUES (?, ?, ?)",
                    (values["name"], duration, price),
                )
            flash("Услуга сохранена.", "success")
            return redirect(url_for("admin.services"), code=303)
    rows = db.execute("SELECT * FROM services ORDER BY id").fetchall()
    return render_template(
        "admin/services.html", rows=rows, entry=entry, values=values, errors=errors
    ), 400 if errors else 200


@bp.route("/specialists", methods=["GET", "POST"], defaults={"entry_id": None})
@bp.route("/specialists/<int:entry_id>", methods=["GET", "POST"])
def specialists(entry_id):
    db = get_db()
    entry = catalog_entry("specialists", entry_id) if entry_id is not None else None
    values = {"name": entry["name"] if entry else "", "active": bool(entry["active"]) if entry else True}
    errors = {}
    if request.method == "POST":
        values = posted_values(values)
        if values["active"] not in {"", "1"}:
            errors["active"] = "Укажите, доступен ли специалист для записи."
        values["active"] = values["active"] == "1"
        validate_name(values["name"], errors)
        if not errors:
            if entry:
                updated = db.execute(
                    "UPDATE specialists SET name = ?, active = ? WHERE id = ?",
                    (values["name"], int(values["active"]), entry_id),
                ).rowcount
                if not updated:
                    abort(404)
            else:
                db.execute(
                    "INSERT INTO specialists (name, active) VALUES (?, ?)",
                    (values["name"], int(values["active"])),
                )
            flash("Специалист сохранён.", "success")
            return redirect(url_for("admin.specialists"), code=303)
    return render_template(
        "admin/specialists.html", rows=all_specialists(), entry=entry, values=values, errors=errors
    ), 400 if errors else 200


@bp.route("/availability", methods=["GET", "POST"], defaults={"entry_id": None})
@bp.route("/availability/<int:entry_id>", methods=["GET", "POST"])
def availability(entry_id):
    db = get_db()
    people = all_specialists()
    entry = catalog_entry("availability", entry_id) if entry_id is not None else None
    values = {
        "specialist": str(entry["specialist_id"]) if entry else "",
        "date": entry["work_date"] if entry else now_local().date().isoformat(),
        "start": entry["start_time"] if entry else "",
        "end": entry["end_time"] if entry else "",
    }
    errors = {}
    if request.method == "POST":
        values = posted_values(values)
        specialist_id = positive_id(values["specialist"])
        work_day = parse_day(values["date"])
        start, end = parse_time(values["start"]), parse_time(values["end"])
        if specialist_id not in {person["id"] for person in people}:
            errors["specialist"] = "Выберите специалиста из списка."
        if work_day is None:
            errors["date"] = "Укажите корректную дату."
        if start is None:
            errors["start"] = "Укажите начало в формате ЧЧ:ММ."
        if end is None:
            errors["end"] = "Укажите окончание в формате ЧЧ:ММ."
        elif start is not None and end <= start:
            errors["end"] = "Окончание должно быть позже начала."
        if not errors:
            fields = (specialist_id, work_day.isoformat(), values["start"], values["end"])
            try:
                if entry:
                    updated = db.execute(
                        """
                        UPDATE availability SET specialist_id = ?, work_date = ?, start_time = ?, end_time = ?
                        WHERE id = ?
                        """,
                        (*fields, entry_id),
                    ).rowcount
                    if not updated:
                        abort(404)
                else:
                    db.execute(
                        """
                        INSERT INTO availability (specialist_id, work_date, start_time, end_time)
                        VALUES (?, ?, ?, ?)
                        """,
                        fields,
                    )
            except sqlite3.IntegrityError as error:
                if error.sqlite_errorcode == sqlite3.SQLITE_CONSTRAINT_FOREIGNKEY:
                    errors["specialist"] = "Этот специалист больше недоступен."
                elif error.sqlite_errorcode == sqlite3.SQLITE_CONSTRAINT_UNIQUE:
                    errors["start"] = "Такой интервал уже есть для выбранного специалиста."
                else:
                    raise
            else:
                flash("Рабочий интервал сохранён.", "success")
                return redirect(url_for("admin.availability"), code=303)

    rows = db.execute(
        """
        SELECT a.*, s.name AS specialist_name
        FROM availability a JOIN specialists s ON s.id = a.specialist_id
        ORDER BY a.work_date DESC, a.start_time, s.name
        """
    ).fetchall()
    return render_template(
        "admin/availability.html", rows=rows, people=people, entry=entry, values=values, errors=errors
    ), 400 if errors else 200


@bp.route("/<entity>/<int:entry_id>/delete", methods=["GET", "POST"])
def delete(entity, entry_id):
    entry = catalog_entry(entity, entry_id)
    title, subject = CATALOG[entity]
    back = url_for(f"admin.{entity}")
    if request.method == "POST":
        try:
            removed = get_db().execute(f"DELETE FROM {entity} WHERE id = ?", (entry["id"],)).rowcount
        except sqlite3.IntegrityError as error:
            if error.sqlite_errorcode not in {
                sqlite3.SQLITE_CONSTRAINT_FOREIGNKEY, sqlite3.SQLITE_CONSTRAINT_TRIGGER,
            }:
                raise
            flash("Удаление невозможно, пока со строкой связаны записи или рабочие интервалы.", "error")
        else:
            if removed:
                flash("Удалено.", "success")
            else:
                flash("Строка уже удалена.", "error")
        return redirect(back, code=303)

    if entity == "availability":
        specialist = catalog_entry("specialists", entry["specialist_id"])
        description = f'{specialist["name"]}, {entry["work_date"]}, {entry["start_time"]}–{entry["end_time"]}'
    else:
        description = entry["name"]
    return render_template(
        "admin/delete.html", title=title, subject=subject, description=description, back=back
    )


@bp.get("/revenue")
def revenue():
    today = now_local().date()
    values = {
        "from": request.args.get("from", local_day(today, -6).isoformat()),
        "to": request.args.get("to", today.isoformat()),
    }
    start_date, end_date = parse_day(values["from"]), parse_day(values["to"])
    errors = {}
    if start_date is None:
        errors["from"] = "Укажите дату начала."
    if end_date is None:
        errors["to"] = "Укажите дату окончания."
    elif start_date is not None and end_date < start_date:
        errors["to"] = "Дата окончания должна быть не раньше начала."

    by_day, by_service = defaultdict(int), defaultdict(int)
    completed = 0
    if not errors:
        start, _ = day_bounds(start_date)
        _, end = day_bounds(end_date)
        rows = get_db().execute(
            """
            SELECT b.starts_at, b.price_kopecks, s.id AS service_id, s.name
            FROM bookings b JOIN services s ON s.id = b.service_id
            WHERE b.status = 'completed' AND b.starts_at >= ? AND b.starts_at < ?
            ORDER BY b.starts_at
            """,
            (start, end),
        )
        for row in rows:
            by_day[from_utc(row["starts_at"]).date()] += row["price_kopecks"]
            by_service[(row["service_id"], row["name"])] += row["price_kopecks"]
            completed += 1
        span = (end_date - start_date).days
        if completed and span <= 31:
            for offset in range(span + 1):
                by_day.setdefault(local_day(start_date, offset), 0)

    days = sorted(by_day.items())
    services = sorted(by_service.items(), key=lambda item: (-item[1], item[0][1].casefold()))
    return render_template(
        "admin/revenue.html",
        errors=errors, values=values, total=sum(by_day.values()), completed=completed,
        days=days, services=services,
        daily_chart={"labels": [day.strftime("%d.%m.%Y") for day, _ in days], "values": [amount for _, amount in days]},
        service_chart={"labels": [key[1] for key, _ in services], "values": [amount for _, amount in services]},
    ), 400 if errors else 200


def all_specialists():
    return get_db().execute("SELECT * FROM specialists ORDER BY id").fetchall()


def catalog_entry(table, entry_id):
    if table not in CATALOG or entry_id > 2**63 - 1:
        abort(404)
    row = get_db().execute(f"SELECT * FROM {table} WHERE id = ?", (entry_id,)).fetchone()
    if row is None:
        abort(404)
    return row


def posted_values(fields):
    return {field: request.form.get(field, "").strip() for field in fields}


def validate_name(value, errors):
    if not 1 <= len(value) <= 100:
        errors["name"] = "Введите название или имя длиной от 1 до 100 символов."
