"""Entrypoint local. O mesmo loop atende os dois protocolos e todos os WebSockets."""

import asyncio
import errno
import json
import logging
import os
import socket
import sys
import webbrowser
from contextlib import ExitStack, closing, nullcontext
from http.client import HTTPConnection, HTTPException
from logging.handlers import RotatingFileHandler
from pathlib import Path

import uvicorn

from automarc.config import Settings
from automarc.mobile.certs import ensure_certificate
from automarc.web.app import create_app


def _configure_logging(directory: Path) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    handlers: list[logging.Handler] = [
        RotatingFileHandler(
            directory / "automarc.log", maxBytes=1_000_000, backupCount=2,
            encoding="utf-8", delay=True,
        )
    ]
    if sys.stderr is not None:
        handlers.append(logging.StreamHandler(sys.stderr))
    else:
        sys.stderr = open(os.devnull, "w", encoding="utf-8")
    if sys.stdout is None:
        sys.stdout = open(os.devnull, "w", encoding="utf-8")
    logging.basicConfig(
        level=logging.INFO, handlers=handlers, force=True,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )


def _running(port: int) -> bool:
    # A resposta genérica {"status":"ok"} também é comum em outros serviços.
    try:
        with closing(HTTPConnection("127.0.0.1", port, timeout=0.4)) as conn:
            conn.request("GET", "/api/health")
            response = conn.getresponse()
            if response.status != 200:
                return False
            data = json.loads(response.read(4096))
            return (
                isinstance(data, dict) and data.get("status") == "ok"
                and data.get("http_port") == port and isinstance(data.get("https_port"), int)
                and isinstance(data.get("mobile_enabled"), bool)
            )
    except (OSError, HTTPException, ValueError):
        return False


async def _bind(
    stack: ExitStack, hosts: set[str], preferred: int, *, http: bool, other: int
) -> tuple[int, list[socket.socket]]:
    # Só aceite uma porta se conseguirmos reservá-la em todas as interfaces.
    step = 1 if preferred <= 65535 - 31 else -1
    for port in range(preferred, preferred + step * 32, step):
        if port == other:
            continue
        with ExitStack() as attempt:
            sockets = []
            try:
                for host in sorted(hosts):
                    sock = attempt.enter_context(socket.socket())
                    sock.bind((host, port))
                    sockets.append(sock)
            except OSError as exc:
                if exc.errno not in (errno.EADDRINUSE, errno.EACCES):
                    raise
                if http:
                    # Outro duplo clique pode ter reservado a porta antes de iniciar o Uvicorn.
                    for delay in (0, 0.25):
                        await asyncio.sleep(delay)
                        if await asyncio.to_thread(_running, port):
                            return port, []
                continue
            stack.enter_context(attempt.pop_all())
            if port != preferred:
                logging.warning("Porta %d indisponível. Usando %d.", preferred, port)
            return port, sockets
    raise OSError(f"Não há portas livres perto de {preferred}")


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
    addresses = {"127.0.0.1"}
    if settings.mobile_enabled:
        addresses.add(ip)
    servers = []
    with ExitStack() as stack:
        settings.http_port, plain = await _bind(
            stack, addresses, settings.http_port, http=True, other=settings.https_port
        )
        url = f"http://127.0.0.1:{settings.http_port}/"
        if not plain:
            logging.info("AutoMARC já está em execução em %s", url)
            if settings.open_browser:
                await asyncio.to_thread(webbrowser.open, url)
            return
        settings.https_port, tls = await _bind(
            stack, addresses, settings.https_port, http=False, other=settings.http_port
        )
        cert, key = ensure_certificate(settings.app_data_dir, ip)
        for port, sockets in ((settings.http_port, plain), (settings.https_port, tls)):
            secure = port == settings.https_port
            config = uvicorn.Config(
                app,
                port=port,
                log_config=None,
                access_log=False,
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
                if not stopping.is_set():
                    logging.info("AutoMARC disponível em %s (HTTPS %d)", url, settings.https_port)
                    if settings.open_browser:
                        await asyncio.to_thread(webbrowser.open, url)
                await stopping.wait()
            finally:
                for server, _ in servers:
                    server.should_exit = True
                await asyncio.gather(*tasks)


def main() -> None:
    settings = Settings()
    _configure_logging(settings.app_data_dir)
    try:
        asyncio.run(serve(settings))
    except KeyboardInterrupt:
        pass
    except Exception:
        logging.exception("Falha ao executar o AutoMARC")
        raise


if __name__ == "__main__":
    main()
