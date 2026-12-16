import argparse
import socket
import webbrowser
from threading import Thread

from werkzeug.serving import ThreadedWSGIServer

from . import create_app


HOST = "127.0.0.1"
DEFAULT_PORT = 5000


class AutoPortServer(ThreadedWSGIServer):
    # Windows can share a listening address when SO_REUSEADDR is enabled.
    allow_reuse_address = not hasattr(socket, "SO_EXCLUSIVEADDRUSE")

    def server_bind(self):
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)

        try:
            super().server_bind()
        except OSError:
            self.server_address = (self.host, 0)
            super().server_bind()


def open_browser(url):
    try:
        if webbrowser.open_new_tab(url):
            return
    except (OSError, webbrowser.Error):
        pass
    print(f"Не удалось открыть браузер автоматически. Откройте {url} вручную.", flush=True)


def main():
    parser = argparse.ArgumentParser(description="Запуск сервера онлайн-записи.")
    parser.add_argument("--auto-port", action="store_true", help="Выбрать свободный порт, если 5000 недоступен.")
    parser.add_argument("--open-browser", action="store_true", help="Открыть сайт в браузере по умолчанию.")
    args = parser.parse_args()
    app = create_app()

    if not args.auto_port and not args.open_browser:
        app.run(host=HOST, port=DEFAULT_PORT, debug=False, use_reloader=False)
        return

    server_class = AutoPortServer if args.auto_port else ThreadedWSGIServer
    with server_class(HOST, DEFAULT_PORT, app) as server:
        url = f"http://{HOST}:{server.port}/"
        print(f"Сайт доступен по адресу {url}\nДля остановки нажмите Ctrl+C.", flush=True)
        if args.open_browser:
            Thread(target=open_browser, args=(url,), daemon=True).start()
        server.serve_forever()


if __name__ == "__main__":
    main()
