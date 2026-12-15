"""Entrypoint local. O mesmo loop atende os dois protocolos e todos os WebSockets."""

from __future__ import annotations

import argparse
import asyncio
import errno
import json
import logging
import os
import socket
import sys
import threading
import webbrowser
from collections.abc import Callable
from contextlib import ExitStack, closing, nullcontext
from http.client import HTTPConnection, HTTPException
from logging.handlers import RotatingFileHandler
from pathlib import Path

import uvicorn

from automarc.config import Settings, UIMode
from automarc.desktop import focus_existing_window, run_desktop_window
from automarc.mobile.certs import ensure_certificate
from automarc.web.app import create_app


def _configure_logging(directory: Path) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    handlers: list[logging.Handler] = [
        RotatingFileHandler(
            directory / "automarc.log",
            maxBytes=1_000_000,
            backupCount=2,
            encoding="utf-8",
            delay=True,
        )
    ]
    if sys.stderr is not None:
        handlers.append(logging.StreamHandler(sys.stderr))
    else:
        sys.stderr = open(os.devnull, "w", encoding="utf-8")
    if sys.stdout is None:
        sys.stdout = open(os.devnull, "w", encoding="utf-8")
    logging.basicConfig(
        level=logging.INFO,
        handlers=handlers,
        force=True,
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
                isinstance(data, dict)
                and data.get("status") == "ok"
                and data.get("http_port") == port
                and isinstance(data.get("https_port"), int)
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


async def serve(
    settings: Settings | None = None,
    *,
    mode: UIMode = "browser",
    on_ready: Callable[[str, bool, Callable[[], None]], None] | None = None,
    on_shutdown: Callable[[], None] | None = None,
) -> None:
    loop = asyncio.get_running_loop()
    stopping = asyncio.Event()

    def request_stop() -> None:
        if not loop.is_closed():
            loop.call_soon_threadsafe(stopping.set)

    app = create_app(settings, shutdown=stopping.set)
    settings = app.state.services.settings
    if settings.http_port == settings.https_port:
        raise ValueError("Use portas HTTP e HTTPS diferentes")
    ip = app.state.services.session.ip
    addresses = {"127.0.0.1"}
    if settings.mobile_enabled:
        addresses.add(ip)
    servers = []
    try:
        with ExitStack() as stack:
            settings.http_port, plain = await _bind(
                stack, addresses, settings.http_port, http=True, other=settings.https_port
            )
            url = f"http://127.0.0.1:{settings.http_port}/"
            if not plain:
                logging.info("AutoMARC já está em execução em %s", url)
                if on_ready is not None:
                    on_ready(url, True, request_stop)
                elif mode == "browser" and settings.open_browser:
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
                tasks = [
                    asyncio.create_task(server.serve(sockets=socks)) for server, socks in servers
                ]
                for task in tasks:
                    task.add_done_callback(lambda _: stopping.set())
                try:
                    while not stopping.is_set() and not all(
                        server.started for server, _ in servers
                    ):
                        await asyncio.sleep(0.05)
                    if not stopping.is_set():
                        logging.info(
                            "AutoMARC disponível em %s (HTTPS %d)", url, settings.https_port
                        )
                        if on_ready is not None:
                            on_ready(url, False, request_stop)
                        elif mode == "browser" and settings.open_browser:
                            await asyncio.to_thread(webbrowser.open, url)
                    await stopping.wait()
                finally:
                    for server, _ in servers:
                        server.should_exit = True
                    await asyncio.gather(*tasks)
    finally:
        if on_shutdown is not None:
            on_shutdown()


def _resolve_mode(settings: Settings, argv: list[str] | None = None) -> UIMode:
    parser = argparse.ArgumentParser(prog="automarc", add_help=True)
    group = parser.add_mutually_exclusive_group()
    group.add_argument(
        "--desktop",
        action="store_true",
        help="Abre em janela desktop nativa standalone (padrão)",
    )
    group.add_argument(
        "--browser",
        action="store_true",
        help="Abre no navegador padrão do sistema",
    )
    group.add_argument(
        "--headless",
        "--no-browser",
        dest="headless",
        action="store_true",
        help="Executa apenas o servidor local sem abrir janela nem navegador",
    )
    args, _ = parser.parse_known_args(argv)
    if args.headless or not settings.open_browser:
        return "headless"
    if args.browser:
        return "browser"
    if args.desktop:
        return "desktop"
    return settings.ui_mode


def _run_desktop(settings: Settings) -> None:
    ready = threading.Event()
    shutdown_done = threading.Event()
    state: dict[str, object] = {
        "url": None,
        "already_running": False,
        "stop": None,
        "error": None,
    }

    def on_ready(url: str, already_running: bool, stop_fn: Callable[[], None]) -> None:
        state["url"] = url
        state["already_running"] = already_running
        state["stop"] = stop_fn
        ready.set()

    def on_shutdown() -> None:
        shutdown_done.set()
        ready.set()

    def worker() -> None:
        try:
            asyncio.run(
                serve(settings, mode="desktop", on_ready=on_ready, on_shutdown=on_shutdown)
            )
        except Exception as exc:
            state["error"] = exc
            logging.exception("Falha no servidor interno do AutoMARC")
            shutdown_done.set()
            ready.set()

    thread = threading.Thread(target=worker, name="automarc-server", daemon=True)
    thread.start()
    ready.wait(timeout=30)

    if state["error"] is not None:
        raise state["error"]  # type: ignore[misc]

    url = state["url"]
    if not isinstance(url, str):
        return

    if state["already_running"]:
        if not focus_existing_window():
            local_close = threading.Event()
            run_desktop_window(
                url, settings, on_close=local_close.set, shutdown_event=local_close
            )
        return

    stop_fn = state["stop"]

    def trigger_stop() -> None:
        if callable(stop_fn):
            stop_fn()

    try:
        run_desktop_window(url, settings, on_close=trigger_stop, shutdown_event=shutdown_done)
    finally:
        trigger_stop()
        thread.join(timeout=10)


def main(argv: list[str] | None = None) -> None:
    settings = Settings()
    _configure_logging(settings.app_data_dir)
    mode = _resolve_mode(settings, argv)
    try:
        if mode == "desktop":
            _run_desktop(settings)
        else:
            asyncio.run(serve(settings, mode=mode))
    except KeyboardInterrupt:
        pass
    except Exception:
        logging.exception("Falha ao executar o AutoMARC")
        raise


if __name__ == "__main__":
    main()
