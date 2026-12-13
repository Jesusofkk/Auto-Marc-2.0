"""Um pareamento ativo por processo e lote. Tokens nunca vão para o SQLite."""

import secrets
import socket
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from io import BytesIO
from ipaddress import IPv4Address

import segno

from automarc.config import Settings


def detect_lan_ip() -> str:
    # Consulta a rota local sem transmitir um datagrama.
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.connect(("192.0.2.1", 9))
            return sock.getsockname()[0]
    except OSError:
        return "127.0.0.1"


def qr_svg(url: str) -> str:
    stream = BytesIO()
    segno.make_qr(url).save(stream, kind="svg", scale=4, light="white", xmldecl=False)
    return stream.getvalue().decode()


class MobileSession:
    def __init__(self, settings: Settings, *, clock: Callable[[], datetime] | None = None):
        self.settings = settings
        self.ip = str(IPv4Address(settings.mobile_lan_ip or detect_lan_ip()))
        self.clock = clock or (lambda: datetime.now(UTC))
        self.batch_id: int | None = None
        self._token = ""
        self.expires_at = self.clock()

    def remaining(self) -> float:
        return max(0, (self.expires_at - self.clock()).total_seconds())

    def valid(self, token: str) -> bool:
        return bool(
            self.settings.mobile_enabled
            and token
            and token.isascii()
            and self.remaining()
            and secrets.compare_digest(self._token, token)
        )

    def revoke(self) -> None:
        self.batch_id = None
        self._token = ""
        self.expires_at = self.clock()

    def rotate(self, batch_id: int) -> None:
        self.batch_id = batch_id
        self._token = secrets.token_urlsafe(32)
        self.expires_at = self.clock() + timedelta(seconds=self.settings.mobile_token_ttl)

    def pairing(self) -> dict:
        if not self.valid(self._token):
            raise ValueError("Pareamento inativo")
        fragment = f"#token={self._token}&batch_id={self.batch_id}"
        http = f"http://{self.ip}:{self.settings.http_port}/mobile{fragment}"
        https = f"https://{self.ip}:{self.settings.https_port}/mobile/live{fragment}"
        return dict(
            batch_id=self.batch_id,
            token=self._token,
            expires_at=self.expires_at,
            http_url=http,
            https_url=https,
            http_qr_svg=qr_svg(http),
            https_qr_svg=qr_svg(https),
        )
