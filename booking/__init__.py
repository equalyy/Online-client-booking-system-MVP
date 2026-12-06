import hmac
import os
import secrets
import sqlite3
from pathlib import Path

from dotenv import load_dotenv
from flask import Flask, abort, render_template, request, session

from . import storage
from .formatting import STATUS_LABELS, booking_date, date_label, date_short, duration_label, money, month_label, time_label


PROJECT_ROOT = Path(__file__).resolve().parent.parent


def create_app(test_config=None):
    load_dotenv(PROJECT_ROOT / ".env")
    app = Flask(__name__, instance_path=str(PROJECT_ROOT / "instance"))
    app.config.from_mapping(
        SECRET_KEY=os.getenv("BOOKING_SESSION_SECRET"),
        ADMIN_PASSWORD_HASH=os.getenv("BOOKING_ADMIN_PASSWORD_HASH"),
        DATABASE=os.getenv("BOOKING_DATABASE") or str(PROJECT_ROOT / "instance" / "booking.sqlite3"),
        AUTO_SEED_DEMO=os.getenv("BOOKING_AUTO_SEED_DEMO", "1") != "0",
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        MAX_CONTENT_LENGTH=64 * 1024,
        TRUSTED_HOSTS=["127.0.0.1", "localhost"],
    )
    if test_config:
        app.config.update(test_config)
    if not app.config["SECRET_KEY"] or not app.config["ADMIN_PASSWORD_HASH"]:
        raise RuntimeError(
            "Задайте BOOKING_SESSION_SECRET и BOOKING_ADMIN_PASSWORD_HASH в окружении "
            "или выполните python -m booking.setup_local."
        )

    from . import admin, demo, public

    app.register_blueprint(public.bp)
    app.register_blueprint(admin.bp)
    app.cli.add_command(demo.seed_demo)
    app.teardown_appcontext(storage.close_db)
    app.jinja_env.filters.update(
        money=money, date_label=date_label, date_short=date_short, duration_label=duration_label,
        time_label=time_label, month_label=month_label, booking_date=booking_date,
    )
    app.jinja_env.globals.update(csrf_token=csrf_token, status_labels=STATUS_LABELS)

    @app.before_request
    def protect_forms():
        if request.method in {"POST", "PUT", "PATCH", "DELETE"}:
            expected = session.get("_csrf")
            supplied = request.form.get("_csrf", "")
            if not expected or not hmac.compare_digest(expected.encode(), supplied.encode()):
                abort(400, description="Форма устарела. Откройте страницу заново и повторите действие.")

    @app.after_request
    def response_headers(response):
        if response.mimetype == "text/html":
            response.headers["Cache-Control"] = "no-store"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'"
        )
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["X-Content-Type-Options"] = "nosniff"
        return response

    @app.errorhandler(400)
    @app.errorhandler(403)
    @app.errorhandler(404)
    @app.errorhandler(413)
    def error_page(error):
        messages = {
            400: error.description,
            403: "Действие доступно только администратору.",
            404: "Страница или запись не найдена.",
            413: "Форма слишком большая. Сократите введённые данные.",
        }
        return render_template("error.html", code=error.code, message=messages[error.code]), error.code

    @app.errorhandler(sqlite3.OperationalError)
    def sqlite_error(error):
        if error.sqlite_errorcode not in {sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED}:
            raise error
        return render_template(
            "error.html", code=503, message="База данных занята. Повторите действие через несколько секунд."
        ), 503

    with app.app_context():
        storage.init_db()
        if app.config["AUTO_SEED_DEMO"]:
            demo.load_examples()
    return app


def csrf_token():
    if "_csrf" not in session:
        session["_csrf"] = secrets.token_urlsafe(32)
    return session["_csrf"]
