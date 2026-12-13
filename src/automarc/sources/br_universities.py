"""Alvos brasileiros (ex. USP/DEDALUS, UNICAMP) definidos pela instituição."""

from dataclasses import dataclass

import httpx

from automarc.config import Settings

from .base import SourceConnector
from .sru_client import SRUClient, SRUProfile
from .z3950_client import Z3950Client


@dataclass(frozen=True)
class Z3950Target:
    name: str
    host: str
    database: str
    port: int = 210

    def connector(self, settings: Settings) -> Z3950Client:
        return Z3950Client(
            self.name, self.host, self.database, self.port, timeout=settings.z3950_timeout
        )


def university_sources(
    client: httpx.AsyncClient, targets: list[Z3950Target | SRUProfile], settings: Settings
) -> list[SourceConnector]:
    return [
        SRUClient(client, t) if isinstance(t, SRUProfile) else t.connector(settings)
        for t in targets
    ]
