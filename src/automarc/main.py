"""Entrypoint local. O mesmo loop atende os dois protocolos e todos os WebSockets."""

import asyncio
import socket
import webbrowser
from contextlib import ExitStack, nullcontext

import uvicorn

from automarc.config import Settings
from automarc.mobile.certs import ensure_certificate
from automarc.web.app import create_app


class _Server(uvicorn.Server):
    def capture_signals(self):
        # asyncio.run já coordena Ctrl+C para as duas tarefas.
        return nullcontext()


async def serve(settings: Settings | None = None) -> None:
    stopping = asyncio.Event()
    app = create_app(settings, shutdown=stopping.set)
    settings = app.state.services.settings
    if settings.http_port == settings.https_port:
        raise ValueError("Use portas HTTP e HTTPS diferentes")
    ip = app.state.services.session.ip
    cert, key = ensure_certificate(settings.app_data_dir, ip)
    addresses = {"127.0.0.1"}
    if settings.mobile_enabled:
        addresses.add(ip)
    servers = []
    with ExitStack() as stack:
        for port in (settings.http_port, settings.https_port):
            sockets = []
            for host in sorted(addresses):
                sock = stack.enter_context(socket.socket(socket.AF_INET, socket.SOCK_STREAM))
                sock.bind((host, port))
                sockets.append(sock)
            secure = port == settings.https_port
            config = uvicorn.Config(
                app,
                port=port,
                lifespan="off",
                proxy_headers=False,
                ssl_certfile=str(cert) if secure else None,
                ssl_keyfile=str(key) if secure else None,
                ws_max_size=8192,
                timeout_graceful_shutdown=10,
            )
            servers.append((_Server(config), sockets))
        async with app.router.lifespan_context(app):
            tasks = [asyncio.create_task(server.serve(sockets=socks)) for server, socks in servers]
            for task in tasks:
                task.add_done_callback(lambda _: stopping.set())
            try:
                while not stopping.is_set() and not all(server.started for server, _ in servers):
                    await asyncio.sleep(0.05)
                if settings.open_browser and not stopping.is_set():
                    await asyncio.to_thread(
                        webbrowser.open, f"http://127.0.0.1:{settings.http_port}/"
                    )
                await stopping.wait()
            finally:
                for server, _ in servers:
                    server.should_exit = True
                await asyncio.gather(*tasks)


def main() -> None:
    try:
        asyncio.run(serve())
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
