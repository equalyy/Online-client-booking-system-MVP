BEGIN;

CREATE TABLE IF NOT EXISTS services (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL CHECK (length(trim(name)) BETWEEN 1 AND 100),
    duration_minutes INTEGER NOT NULL CHECK (duration_minutes BETWEEN 1 AND 1439),
    price_kopecks INTEGER NOT NULL CHECK (price_kopecks >= 0)
);

CREATE TABLE IF NOT EXISTS specialists (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL CHECK (length(trim(name)) BETWEEN 1 AND 100),
    active INTEGER NOT NULL DEFAULT 1 CHECK (active IN (0, 1))
);

CREATE TABLE IF NOT EXISTS availability (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    specialist_id INTEGER NOT NULL REFERENCES specialists (id) ON DELETE RESTRICT,
    work_date TEXT NOT NULL,
    start_time TEXT NOT NULL,
    end_time TEXT NOT NULL CHECK (start_time < end_time),
    UNIQUE (specialist_id, work_date, start_time, end_time)
);

CREATE TABLE IF NOT EXISTS bookings (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    service_id INTEGER NOT NULL REFERENCES services (id) ON DELETE RESTRICT,
    specialist_id INTEGER NOT NULL REFERENCES specialists (id) ON DELETE RESTRICT,
    starts_at TEXT NOT NULL,
    ends_at TEXT NOT NULL CHECK (starts_at < ends_at),
    price_kopecks INTEGER NOT NULL CHECK (price_kopecks >= 0),
    client_name TEXT NOT NULL,
    client_phone TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'confirmed'
        CHECK (status IN ('confirmed', 'completed', 'cancelled', 'no_show')),
    cancellation_token TEXT NOT NULL UNIQUE
);

CREATE INDEX IF NOT EXISTS bookings_specialist_start
    ON bookings (specialist_id, starts_at);
CREATE INDEX IF NOT EXISTS bookings_start
    ON bookings (starts_at);

CREATE TABLE IF NOT EXISTS metadata (
    key TEXT PRIMARY KEY
);

COMMIT;
