import argparse
import os
import secrets
from getpass import getpass

from werkzeug.security import generate_password_hash

from . import PROJECT_ROOT


# Хеш пароля для учебного запуска. Приложение читает его из локального окружения.
DEMO_PASSWORD_HASH = "scrypt:32768:8:1$dO3gboLbFSPQjWoG$87df6264d4b02fa21d254c221bc9e24cf8d428d1acbdb7aae3b29c131453e01b2879bbb307eb61256b27bca78eaf6fb330662e2f5d215ed3931914e1a3d83eb6"


def main():
    parser = argparse.ArgumentParser(description="Подготовить локальную конфигурацию.")
    parser.add_argument("--custom-password", action="store_true", help="Задать свой пароль при создании .env.")
    args = parser.parse_args()
    path = PROJECT_ROOT / ".env"
    if path.exists():
        print("Локальная конфигурация уже существует.")
        return

    settings = {}
    if not os.getenv("BOOKING_SESSION_SECRET"):
        settings["BOOKING_SESSION_SECRET"] = secrets.token_hex(32)
    if args.custom_password:
        if os.getenv("BOOKING_ADMIN_PASSWORD_HASH"):
            parser.error("Хеш пароля уже задан в переменной BOOKING_ADMIN_PASSWORD_HASH.")
        password = getpass("Пароль администратора: ")
        if not 1 <= len(password) <= 128 or password != getpass("Повторите пароль: "):
            parser.error("Пароли должны совпадать и содержать от 1 до 128 символов.")
        settings["BOOKING_ADMIN_PASSWORD_HASH"] = generate_password_hash(password)
    elif not os.getenv("BOOKING_ADMIN_PASSWORD_HASH"):
        settings["BOOKING_ADMIN_PASSWORD_HASH"] = DEMO_PASSWORD_HASH
    if not settings:
        print("Локальная конфигурация получена из окружения.")
        return

    try:
        descriptor = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    except FileExistsError:
        print("Локальная конфигурация уже существует.")
        return
    with os.fdopen(descriptor, "w", encoding="utf-8") as file:
        for name, value in settings.items():
            file.write(f"{name}='{value}'\n")
    print("Локальная конфигурация создана.")


if __name__ == "__main__":
    main()
