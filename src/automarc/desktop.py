"""Janela desktop nativa standalone (Windows WebView2 via pywebview)."""

from __future__ import annotations

import base64
import ctypes
import logging
import sys
import threading
import webbrowser
from collections.abc import Callable
from pathlib import Path

from automarc.config import Settings

WINDOW_TITLE = "AutoMARC 2.0 — Catalogação MARC21"


def focus_existing_window() -> bool:
    """Se já houver uma janela do AutoMARC aberta no Windows, traz para frente."""
    if sys.platform != "win32":
        return False
    try:
        user32 = ctypes.windll.user32
        hwnd = user32.FindWindowW(None, WINDOW_TITLE)
        if not hwnd:
            return False
        sw_restore = 9
        user32.ShowWindow(hwnd, sw_restore)
        user32.SetForegroundWindow(hwnd)
        return True
    except Exception:
        return False


def _icon_path() -> str | None:
    root = getattr(sys, "_MEIPASS", None)
    candidates = []
    if root is not None:
        base = Path(root)
        candidates.append(base / "automarc" / "web" / "static" / "automarc.ico")
        candidates.append(base / "web" / "static" / "automarc.ico")
    candidates.append(Path(__file__).resolve().parent / "web" / "static" / "automarc.ico")
    for path in candidates:
        if path.is_file():
            return str(path)
    return None


class DesktopBridge:
    """Ponte JS -> Python exposta em window.pywebview.api dentro da janela desktop."""

    def __init__(self, default_dir: Path) -> None:
        self._default_dir = default_dir
        self._window = None

    def attach(self, window) -> None:
        self._window = window

    def save_export(self, filename: str, base64_data: str) -> dict[str, object]:
        """Abre a caixa nativa 'Salvar como...' do Windows para gravar o arquivo MARC."""
        import webview

        if self._window is None:
            return {"saved": False, "error": "Janela indisponível"}

        safe_name = Path(filename or "automarc.mrc").name
        ext = Path(safe_name).suffix.lower()
        file_types_map = {
            ".mrc": ("Registros MARC21 ISO 2709 (*.mrc)", "Todos os arquivos (*.*)"),
            ".mrk": ("MARCMaker / MarcEdit (*.mrk)", "Todos os arquivos (*.*)"),
            ".xml": ("MARCXML (*.xml)", "Todos os arquivos (*.*)"),
        }
        file_types = file_types_map.get(
            ext,
            (
                "Registros MARC21 (*.mrc;*.mrk;*.xml)",
                "Todos os arquivos (*.*)",
            ),
        )
        self._default_dir.mkdir(parents=True, exist_ok=True)
        selected = self._window.create_file_dialog(
            webview.FileDialog.SAVE,
            directory=str(self._default_dir),
            save_filename=safe_name,
            file_types=file_types,
        )
        if not selected:
            return {"saved": False, "cancelled": True}

        target_raw = selected[0] if isinstance(selected, (list, tuple)) else str(selected)
        target = Path(target_raw)
        if ext and target.suffix.lower() != ext:
            target = target.with_suffix(ext)

        payload = base64.b64decode(base64_data)
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp = target.with_suffix(target.suffix + ".tmp")
        try:
            tmp.write_bytes(payload)
            tmp.replace(target)
        finally:
            tmp.unlink(missing_ok=True)
        self._default_dir = target.parent
        return {"saved": True, "path": str(target), "filename": target.name}


def run_desktop_window(
    url: str,
    settings: Settings,
    *,
    on_close: Callable[[], None],
    shutdown_event: threading.Event,
) -> None:
    """Abre a interface do AutoMARC em janela desktop dedicada (Edge WebView2)."""
    try:
        import webview
    except Exception:
        logging.exception("pywebview indisponível; abrindo no navegador padrão como fallback.")
        webbrowser.open(url)
        shutdown_event.wait()
        return

    webview.settings["ALLOW_DOWNLOADS"] = True
    webview.settings["OPEN_EXTERNAL_LINKS_IN_BROWSER"] = True

    storage_dir = settings.app_data_dir / "webview"
    storage_dir.mkdir(parents=True, exist_ok=True)

    bridge = DesktopBridge(settings.output_dir)
    window = webview.create_window(
        title=WINDOW_TITLE,
        url=url,
        js_api=bridge,
        width=1380,
        height=860,
        min_size=(1024, 680),
        resizable=True,
        text_select=True,
        background_color="#F7F5F0",
    )
    bridge.attach(window)

    closed_once = threading.Event()

    def _on_closed() -> None:
        if not closed_once.is_set():
            closed_once.set()
            on_close()

    window.events.closed += _on_closed

    def _watch_shutdown() -> None:
        shutdown_event.wait()
        if not closed_once.is_set():
            try:
                window.destroy()
            except Exception:
                pass

    watcher = threading.Thread(target=_watch_shutdown, name="automarc-window-watch", daemon=True)
    watcher.start()

    gui = "edgechromium" if sys.platform == "win32" else None
    try:
        webview.start(
            gui=gui,
            private_mode=False,
            storage_path=str(storage_dir),
            icon=_icon_path(),
        )
    except Exception:
        logging.exception(
            "Não foi possível iniciar a janela nativa WebView2; usando navegador como fallback."
        )
        webbrowser.open(url)
        shutdown_event.wait()
    finally:
        _on_closed()
