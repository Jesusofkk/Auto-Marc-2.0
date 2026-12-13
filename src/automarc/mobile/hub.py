"""Entrega de notificações no loop compartilhado pelos dois servidores."""

import asyncio
from typing import Literal

from fastapi import WebSocket, WebSocketDisconnect
from pydantic import BaseModel

type Role = Literal["desktop", "mobile"]


class Hub:
    def __init__(self):
        self.clients: dict[Role, dict[WebSocket, asyncio.Lock]] = {"desktop": {}, "mobile": {}}

    async def connect(self, ws: WebSocket, role: Role) -> None:
        await ws.accept()
        self.register(ws, role)

    def register(self, ws: WebSocket, role: Role) -> None:
        self.clients[role][ws] = asyncio.Lock()

    def discard(self, ws: WebSocket) -> None:
        for group in self.clients.values():
            group.pop(ws, None)

    async def send(self, ws: WebSocket, event: BaseModel) -> None:
        lock = self.clients["desktop"].get(ws) or self.clients["mobile"].get(ws)
        if lock is None:
            return
        try:
            async with lock, asyncio.timeout(2):
                await ws.send_json(event.model_dump(mode="json", exclude_none=True))
        except (TimeoutError, RuntimeError, OSError, WebSocketDisconnect):
            self.discard(ws)

    async def broadcast(self, event: BaseModel, role: Role = "desktop") -> None:
        await asyncio.gather(*(self.send(ws, event) for ws in tuple(self.clients[role])))

    async def close(self, role: Role, code: int = 1001) -> None:
        for ws, lock in list(self.clients[role].items()):
            self.discard(ws)
            try:
                async with lock, asyncio.timeout(2):
                    await ws.close(code=code)
            except (TimeoutError, RuntimeError, OSError, WebSocketDisconnect):
                pass
