import re
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from pathlib import Path
from threading import Barrier
from urllib.parse import urlencode

from werkzeug.security import generate_password_hash

from booking import create_app
from booking.formatting import from_utc, money, now_local, parse_price
from booking.scheduling import day_slots
from booking.storage import get_db


TEST_PASSWORD = "unit-test-password"
TEST_PASSWORD_HASH = generate_password_hash(TEST_PASSWORD, method="scrypt:1024:8:1")


class BookingTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.config = {
            "TESTING": True,
            "DATABASE": str(Path(directory.name) / "test.sqlite3"),
            "AUTO_SEED_DEMO": False,
            "SECRET_KEY": "test-key-not-used-by-the-running-app",
            "ADMIN_PASSWORD_HASH": TEST_PASSWORD_HASH,
        }
        self.app = create_app(self.config)
        self.client = self.app.test_client()
        self.day = now_local().date() + timedelta(days=2)
        with self.app.app_context():
            db = get_db()
            self.service = db.execute(
                "INSERT INTO services (name, duration_minutes, price_kopecks) VALUES ('Тестовая услуга', 60, 125050)"
            ).lastrowid
            self.specialist = db.execute("INSERT INTO specialists (name) VALUES ('Тестовый специалист')").lastrowid
            self.other_specialist = db.execute("INSERT INTO specialists (name) VALUES ('Другой специалист')").lastrowid
            db.executemany(
                """
                INSERT INTO availability (specialist_id, work_date, start_time, end_time)
                VALUES (?, ?, '10:00', '13:00')
                """,
                [(self.specialist, self.day.isoformat()), (self.other_specialist, self.day.isoformat())],
            )

    def rows(self):
        with self.app.app_context():
            return get_db().execute("SELECT * FROM bookings ORDER BY id").fetchall()

    @staticmethod
    def csrf(client, path):
        response = client.get(path)
        assert response.status_code == 200, (path, response.status_code)
        match = re.search(rb'name="_csrf" value="([^"]+)"', response.data)
        assert match is not None, path
        return match.group(1).decode()

    def selection(self, time="10:00", *, day=None, specialist=None):
        return {
            "service": self.service,
            "specialist": specialist or self.specialist,
            "date": (day or self.day).isoformat(),
            "time": time,
        }

    def booking_form(self, client, **selection):
        return {
            **selection,
            "name": "Проверочный клиент",
            "phone": "+7 000 000-00-01",
            "_csrf": self.csrf(client, "/booking?" + urlencode(selection)),
        }

    def book(self, time="10:00", *, client=None, specialist=None):
        client = client or self.client
        return client.post("/booking", data=self.booking_form(client, **self.selection(time, specialist=specialist)))

    def login(self, client=None):
        client = client or self.client
        csrf = self.csrf(client, "/admin/login")
        response = client.post("/admin/login", data={"_csrf": csrf, "password": TEST_PASSWORD})
        self.assertEqual(response.status_code, 303)
        return self.csrf(client, "/admin/")

    def test_sixty_minute_booking_blocks_overlap_but_allows_adjacent_slot(self):
        self.assertEqual(self.book().status_code, 303)
        page = self.client.get(f"/?date={self.day.isoformat()}")
        self.assertRegex(page.get_data(as_text=True), r'value="10:30"\s+disabled')
        self.assertNotRegex(page.get_data(as_text=True), r'value="11:00"\s+disabled')
        self.assertNotIn("Проверочный клиент", page.get_data(as_text=True))
        self.assertNotIn("+7 000 000-00-01", page.get_data(as_text=True))
        self.assertEqual(self.book("11:00").status_code, 303)
        self.assertEqual(self.book("10:30", specialist=self.other_specialist).status_code, 303)
        first, second, _ = self.rows()
        self.assertEqual(first["ends_at"], second["starts_at"])
        self.assertEqual(from_utc(first["starts_at"]).hour, 10)
        self.assertTrue(first["starts_at"].endswith("+00:00"))

    def test_simultaneous_http_requests_only_create_one_booking(self):
        ready = Barrier(2)

        def post():
            with self.app.test_client() as client:
                form = self.booking_form(client, **self.selection())
                ready.wait(timeout=5)
                return client.post("/booking", data=form).status_code

        with ThreadPoolExecutor(max_workers=2) as pool:
            outcomes = [pool.submit(post), pool.submit(post)]
            self.assertEqual(sorted(job.result(timeout=10) for job in outcomes), [303, 409])
        self.assertEqual(len(self.rows()), 1)

    def test_cancellation_requires_valid_token_and_csrf_and_releases_only_one_slot(self):
        self.assertEqual(self.book().status_code, 303)
        self.assertEqual(self.book("11:00").status_code, 303)
        token = self.rows()[0]["cancellation_token"]
        url = "/cancel/" + token
        self.assertNotEqual(token, self.rows()[1]["cancellation_token"])
        outsider = self.app.test_client()
        self.assertEqual(outsider.get("/confirmation").status_code, 404)
        page = outsider.get(url)
        self.assertNotIn("Проверочный клиент", page.get_data(as_text=True))
        self.assertEqual(self.rows()[0]["status"], "confirmed")
        csrf = self.csrf(outsider, url)
        self.assertEqual(outsider.post("/cancel/" + "x" * 43, data={"_csrf": csrf}).status_code, 404)
        self.assertEqual(outsider.post(url).status_code, 400)
        self.assertEqual(self.rows()[0]["status"], "confirmed")
        self.assertEqual(outsider.post(url, data={"_csrf": csrf}).status_code, 303)
        self.assertEqual([row["status"] for row in self.rows()], ["cancelled", "confirmed"])
        self.assertEqual(self.book().status_code, 303)

    def test_validation_preserves_existing_data_and_prevents_past_booking(self):
        self.assertEqual(self.book("11:00").status_code, 303)
        form = self.booking_form(self.client, **self.selection())
        invalid = self.client.post("/booking", data={**form, "name": "", "phone": "abc"})
        self.assertEqual(invalid.status_code, 400)
        self.assertIn('id="phone-error"', invalid.get_data(as_text=True))
        self.assertIn('id="name-error"', invalid.get_data(as_text=True))
        yesterday = now_local().date() - timedelta(days=1)
        with self.app.app_context():
            get_db().execute(
                "INSERT INTO availability (specialist_id, work_date, start_time, end_time) VALUES (?, ?, '10:00', '13:00')",
                (self.specialist, yesterday.isoformat()),
            )
        past = self.client.post("/booking", data={**form, "date": yesterday.isoformat()})
        self.assertEqual(past.status_code, 409)
        self.assertEqual(len(self.rows()), 1)
        self.assertEqual(self.rows()[0]["client_name"], "Проверочный клиент")

    def test_thirty_minute_steps_are_anchored_to_window_and_fit_before_end(self):
        with self.app.app_context():
            db = get_db()
            db.execute(
                "UPDATE availability SET start_time = '10:15', end_time = '12:00' WHERE specialist_id = ?",
                (self.specialist,),
            )
            service = db.execute("SELECT * FROM services WHERE id = ?", (self.service,)).fetchone()
            slots = day_slots(service, self.specialist, self.day, now_local())
        self.assertEqual([slot.label for slot in slots], ["10:15", "10:45"])
        self.assertEqual(self.book("10:45").status_code, 303)
        self.assertEqual(from_utc(self.rows()[0]["ends_at"]).strftime("%H:%M"), "11:45")

    def test_availability_and_snapshots_after_service_edit_and_restart(self):
        self.assertEqual(self.book().status_code, 303)
        original = self.rows()[0]
        self.assertEqual(
            self.client.post(
                f"/admin/services/{self.service}",
                data={"_csrf": self.login(), "name": "Обновлённая услуга", "duration": "30", "price": "2500,15"},
            ).status_code,
            303,
        )
        self.assertEqual(self.book("11:00").status_code, 303)
        self.assertEqual(
            self.client.post(
                f'/admin/bookings/{original["id"]}/status',
                data={"_csrf": self.csrf(self.client, "/admin/"), "new_status": "completed", "date": self.day.isoformat()},
            ).status_code,
            303,
        )
        with create_app(self.config).test_client() as restarted:
            self.login(restarted)
            calendar = restarted.get(f"/admin/?date={self.day.isoformat()}&status=completed")
            self.assertIn("10:00–11:00", calendar.get_data(as_text=True))
            self.assertIn("Обновлённая услуга", calendar.get_data(as_text=True))
            period = self.day.isoformat()
            result = restarted.get(f"/admin/revenue?from={period}&to={period}").get_data(as_text=True)
            self.assertIn(money(125050), result)
            self.assertIn("125050", result)
            self.assertIn('data-chart="day"', result)
            self.assertIn('data-chart="service"', result)
            self.assertNotIn("250015", result)
            excluded = (self.day + timedelta(days=1)).isoformat()
            result = restarted.get(f"/admin/revenue?from={excluded}&to={excluded}").get_data(as_text=True)
            self.assertIn(money(0), result)
        first, second = self.rows()
        self.assertEqual(first["ends_at"], original["ends_at"])
        self.assertEqual(first["price_kopecks"], 125050)
        self.assertEqual(second["price_kopecks"], 250015)
        self.assertEqual(from_utc(second["ends_at"]).strftime("%H:%M"), "11:30")

    def test_statuses_are_terminal_and_only_cancelled_releases_time(self):
        for time in ("10:00", "11:00", "12:00"):
            self.assertEqual(self.book(time).status_code, 303)
        csrf = self.login()
        for row, status in zip(self.rows(), ("completed", "no_show", "cancelled"), strict=True):
            path = f'/admin/bookings/{row["id"]}/status'
            self.client.post(path, data={"_csrf": csrf, "new_status": "invalid"})
            self.assertEqual(self.rows()[row["id"] - 1]["status"], "confirmed")
            self.client.post(path, data={"_csrf": csrf, "new_status": status})
            self.client.post(path, data={"_csrf": csrf, "new_status": "completed" if status != "completed" else "cancelled"})
        self.assertEqual([row["status"] for row in self.rows()], ["completed", "no_show", "cancelled"])
        page = self.client.get(f"/?date={self.day.isoformat()}").get_data(as_text=True)
        self.assertRegex(page, r'value="10:00"\s+disabled')
        self.assertRegex(page, r'value="11:00"\s+disabled')
        self.assertNotRegex(page, r'value="12:00"\s+disabled')
        self.assertEqual(self.book("12:00").status_code, 303)

    def test_admin_requires_password_and_csrf_and_escapes_catalog_data(self):
        self.assertEqual(self.client.get("/admin/services").status_code, 302)
        csrf = self.csrf(self.client, "/admin/login")
        self.assertEqual(self.client.post("/admin/services", data={"_csrf": csrf}).status_code, 403)
        self.assertEqual(self.client.post("/admin/login", data={"password": TEST_PASSWORD}).status_code, 400)
        self.assertEqual(self.client.post("/admin/login", data={"_csrf": csrf, "password": "wrong"}).status_code, 401)
        self.assertEqual(
            self.client.post(
                "/admin/services",
                data={"_csrf": self.login(), "name": "<b>Услуга</b>", "duration": "15", "price": "0,05"},
            ).status_code,
            303,
        )
        page = self.client.get("/").get_data(as_text=True)
        self.assertIn("&lt;b&gt;Услуга&lt;/b&gt;", page)
        self.assertNotIn("<b>Услуга</b>", page)
        self.assertIn(money(5), page)

    def test_catalog_supports_updates_and_confirmed_removal_without_damaging_bookings(self):
        self.assertEqual(self.book().status_code, 303)
        csrf = self.login()
        delete_url = f"/admin/services/{self.service}/delete"
        self.assertIn("Подтвердить удаление", self.client.get(delete_url).get_data(as_text=True))
        self.assertEqual(self.client.post(delete_url, data={"_csrf": csrf}).status_code, 303)
        with self.app.app_context():
            self.assertIsNotNone(get_db().execute("SELECT id FROM services WHERE id = ?", (self.service,)).fetchone())
        self.assertEqual(
            self.client.post(f"/admin/specialists/{self.specialist}", data={"_csrf": csrf, "name": "Неактивный"}).status_code,
            303,
        )
        self.assertNotIn("Неактивный", self.client.get("/").get_data(as_text=True))
        interval = {"_csrf": csrf, "specialist": self.specialist, "date": self.day.isoformat(), "start": "13:00", "end": "16:00"}
        self.assertEqual(self.client.post("/admin/availability", data={**interval, "end": "12:00"}).status_code, 400)
        self.assertEqual(self.client.post("/admin/availability", data=interval).status_code, 303)
        with self.app.app_context():
            entry = get_db().execute("SELECT id FROM availability WHERE start_time = '13:00'").fetchone()["id"]
        self.assertEqual(
            self.client.post(f"/admin/availability/{entry}", data={**interval, "end": "17:00"}).status_code,
            303,
        )
        self.assertEqual(
            self.client.post(f"/admin/availability/{entry}/delete", data={"_csrf": csrf}).status_code,
            303,
        )
        self.assertEqual(len(self.rows()), 1)

    def test_demo_seed_is_idempotent_and_refuses_existing_work_data(self):
        existing = self.app.test_cli_runner().invoke(args=["seed-demo"])
        self.assertEqual(existing.exit_code, 1)
        demo_config = {**self.config, "DATABASE": str(Path(self.config["DATABASE"]).with_name("demo.sqlite3"))}
        demo_app = create_app(demo_config)
        runner = demo_app.test_cli_runner()
        self.assertEqual(runner.invoke(args=["seed-demo"]).exit_code, 0)
        self.assertIn("уже были загружены", runner.invoke(args=["seed-demo"]).output)

    def test_startup_shows_demo_data_and_preserves_edits_after_restart(self):
        demo_config = {
            **self.config,
            "AUTO_SEED_DEMO": True,
            "DATABASE": str(Path(self.config["DATABASE"]).with_name("auto-demo.sqlite3")),
        }
        demo_app = create_app(demo_config)
        page = demo_app.test_client().get("/").get_data(as_text=True)
        self.assertIn("Стрижка", page)
        self.assertIn("Анна Маркова", page)
        self.assertIn("Демонстрационные данные вымышлены", page)
        self.assertIn('input type="radio" name="time"', page)
        with demo_app.app_context():
            get_db().execute("UPDATE services SET name = 'Обновлённая стрижка' WHERE name = 'Стрижка'")

        restarted = create_app(demo_config)
        self.assertIn("Обновлённая стрижка", restarted.test_client().get("/").get_data(as_text=True))
        with restarted.app_context():
            db = get_db()
            self.assertEqual(db.execute("SELECT count(*) FROM services").fetchone()[0], 4)
            self.assertEqual(db.execute("SELECT count(*) FROM specialists").fetchone()[0], 3)
            self.assertEqual(db.execute("SELECT count(DISTINCT work_date) FROM availability").fetchone()[0], 7)
            self.assertEqual(db.execute("SELECT count(*) FROM bookings").fetchone()[0], 12)

    def test_startup_keeps_existing_work_database(self):
        restarted = create_app({**self.config, "AUTO_SEED_DEMO": True})
        with restarted.app_context():
            db = get_db()
            services = db.execute("SELECT name FROM services").fetchall()
            self.assertEqual([row["name"] for row in services], ["Тестовая услуга"])
            self.assertEqual(db.execute("SELECT count(*) FROM bookings").fetchone()[0], 0)


class MoneyTest(unittest.TestCase):
    def test_exact_kopecks(self):
        self.assertEqual(parse_price("1000,05"), 100005)
        self.assertEqual(parse_price("0.1") + parse_price("0.2"), parse_price("0.30"))
        self.assertEqual(money(100005), "1\u00a0000,05\u00a0₽")
        self.assertIsNone(parse_price("12,343"))
        self.assertIsNone(parse_price("-12"))
