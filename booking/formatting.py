import re
from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo


MOSCOW = ZoneInfo("Europe/Moscow")
MONTHS = (
    "января", "февраля", "марта", "апреля", "мая", "июня",
    "июля", "августа", "сентября", "октября", "ноября", "декабря",
)
WEEKDAYS = ("пн", "вт", "ср", "чт", "пт", "сб", "вс")
STATUS_LABELS = {
    "confirmed": "Подтверждена",
    "completed": "Выполнена",
    "cancelled": "Отменена",
    "no_show": "Неявка",
}
FINAL_STATUSES = ("completed", "cancelled", "no_show")
MIN_DAY = date(2, 1, 1)
MAX_DAY = date(9998, 12, 31)


def now_local():
    return datetime.now(MOSCOW)


def parse_day(value):
    if not value or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
        return None
    try:
        parsed = date.fromisoformat(value)
    except ValueError:
        return None
    return parsed if MIN_DAY <= parsed <= MAX_DAY else None


def parse_time(value):
    if not value or not re.fullmatch(r"[0-9]{2}:[0-9]{2}", value):
        return None
    try:
        return time.fromisoformat(value)
    except ValueError:
        return None


def positive_id(value):
    if not value or not re.fullmatch(r"[0-9]{1,19}", value):
        return None
    number = int(value)
    return number if 0 < number <= 2**63 - 1 else None


def local_day(day, offset):
    ordinal = min(MAX_DAY.toordinal(), max(MIN_DAY.toordinal(), day.toordinal() + offset))
    return date.fromordinal(ordinal)


def utc_text(moment):
    return moment.astimezone(UTC).isoformat(timespec="seconds")


def from_utc(value):
    return datetime.fromisoformat(value).astimezone(MOSCOW)


def day_bounds(day):
    return (
        utc_text(datetime.combine(day, time.min, MOSCOW)),
        utc_text(datetime.combine(day + timedelta(days=1), time.min, MOSCOW)),
    )


def money(amount):
    rubles, kopecks = divmod(amount, 100)
    grouped = f"{rubles:,}".replace(",", "\u00a0")
    return f"{grouped},{kopecks:02}\u00a0₽"


def parse_price(value):
    if not re.fullmatch(r"[0-9]{1,12}(?:[.,][0-9]{1,2})?", value):
        return None
    rubles, _, kopecks = value.replace(",", ".").partition(".")
    return int(rubles) * 100 + int(kopecks.ljust(2, "0"))


def date_label(day):
    return f"{day.day} {MONTHS[day.month - 1]} {day.year}"


def duration_label(minutes):
    return f"{minutes} мин"


def time_label(value):
    return from_utc(value).strftime("%H:%M")


def date_short(day):
    return f"{day.day} {MONTHS[day.month - 1]}"


def month_label(day):
    months = (
        "Январь", "Февраль", "Март", "Апрель", "Май", "Июнь",
        "Июль", "Август", "Сентябрь", "Октябрь", "Ноябрь", "Декабрь",
    )
    return f"{months[day.month - 1]} {day.year}"


def booking_date(value):
    return date_label(from_utc(value).date())
