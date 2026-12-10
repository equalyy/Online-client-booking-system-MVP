import argparse
import socket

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


def main():
    parser = argparse.ArgumentParser(description="Запуск сервера онлайн-записи.")
    parser.add_argument("--auto-port", action="store_true", help="Выбрать свободный порт, если 5000 недоступен.")
    args = parser.parse_args()
    app = create_app()

    if not args.auto_port:
        app.run(host=HOST, port=DEFAULT_PORT, debug=False, use_reloader=False)
        return

    with AutoPortServer(HOST, DEFAULT_PORT, app) as server:
        print(f"Откройте http://{HOST}:{server.port} в браузере. Для остановки нажмите Ctrl+C.", flush=True)
        server.serve_forever()


if __name__ == "__main__":
    main()
