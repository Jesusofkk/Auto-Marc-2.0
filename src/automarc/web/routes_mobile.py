import asyncio
from typing import Annotated

from fastapi import (
    APIRouter,
    Form,
    HTTPException,
    Request,
    UploadFile,
    WebSocket,
    WebSocketDisconnect,
)
from pydantic import ValidationError
from starlette.requests import HTTPConnection

from automarc.sources import SearchQuery
from automarc.vision import ImageDocumentKind

from .schemas import ISBN, BatchRef, Command, Event, Pairing, Receipt
from .services import Service, Services, read_upload

router = APIRouter(tags=["Câmera"])


@router.post("/api/mobile/pairing")
async def rotate(body: BatchRef, s: Service) -> Pairing:
    if not s.settings.mobile_enabled:
        raise HTTPException(403, "Câmera móvel desativada")
    s.batch(body.batch_id)
    s.session.rotate(body.batch_id)
    pair = Pairing(**s.session.pairing())
    await s.hub.close("mobile", 4001)
    return pair


@router.get("/api/mobile/pairing")
async def current(s: Service) -> Pairing:
    try:
        return Pairing(**s.session.pairing())
    except ValueError as exc:
        raise HTTPException(404, "Pareamento inativo") from exc


@router.delete("/api/mobile/pairing", status_code=204)
async def revoke(s: Service) -> None:
    s.session.revoke()
    await s.hub.close("mobile", 4001)


def paired_batch(request: HTTPConnection, s: Services) -> int:
    scheme, _, token = request.headers.get("authorization", "").partition(" ")
    if scheme.lower() != "bearer" or not s.session.valid(token) or s.session.batch_id is None:
        raise HTTPException(401, "Pareamento inválido ou expirado")
    return s.session.batch_id


async def accepted(s: Services, item_id: int) -> Receipt:
    response = Receipt(item_id=item_id, status="pending")
    await s.hub.broadcast(Event(type="capture.accepted", **response.model_dump()), "mobile")
    return response


@router.post("/api/mobile/isbn", status_code=202)
async def isbn(request: Request, body: ISBN, s: Service) -> Receipt:
    (row,) = await s.submit(paired_batch(request, s), [SearchQuery(isbn=body.isbn)])
    return await accepted(s, row.id)


@router.post("/api/mobile/capture", status_code=202)
async def capture(
    request: Request,
    file: UploadFile,
    s: Service,
    kind: Annotated[ImageDocumentKind, Form()] = ImageDocumentKind.UNKNOWN,
) -> Receipt:
    photo = await read_upload(file, s.settings.vision_max_bytes)
    (row,) = await s.submit(paired_batch(request, s), [photo], kind)
    return await accepted(s, row.id)


@router.websocket("/ws/desktop")
async def desktop(ws: WebSocket):
    s: Services = ws.app.state.services
    await s.hub.connect(ws, "desktop")
    try:
        await s.hub.send(ws, Event(type="connected", count=len(s.hub.clients["mobile"])))
        while True:
            try:
                command = Command.model_validate_json(await ws.receive_text())
            except (KeyError, ValidationError):
                await s.hub.send(ws, Event(type="error", message="Comando inválido"))
                continue
            if command.type == "ping":
                await s.hub.send(ws, Event(type="pong"))
            elif s.session.remaining() and s.hub.clients["mobile"]:
                await s.hub.broadcast(Event(type="capture.request", kind=command.kind), "mobile")
            else:
                await s.hub.send(ws, Event(type="error", message="Nenhuma câmera conectada"))
    except WebSocketDisconnect:
        pass
    finally:
        s.hub.discard(ws)


@router.websocket("/ws/mobile")
async def mobile(ws: WebSocket):
    s: Services = ws.app.state.services
    await ws.accept()
    try:
        auth = await asyncio.wait_for(ws.receive_json(), timeout=5)
        token = auth.get("token") if isinstance(auth, dict) else None
    except WebSocketDisconnect:
        return
    except (TimeoutError, ValueError, KeyError):
        token = None
    if not isinstance(token, str) or not s.session.valid(token):
        await ws.close(code=4001)
        return
    batch_id = s.session.batch_id
    s.hub.register(ws, "mobile")
    try:
        await s.hub.send(ws, Event(type="connected", batch_id=batch_id))
        await s.hub.broadcast(
            Event(type="mobile.connected", batch_id=batch_id, count=len(s.hub.clients["mobile"]))
        )
        while ws in s.hub.clients["mobile"] and s.session.valid(token):
            message = await asyncio.wait_for(ws.receive_text(), timeout=s.session.remaining())
            if not s.session.valid(token):
                break
            try:
                command = Command.model_validate_json(message)
                if command.type != "ping":
                    raise ValueError
                await s.hub.send(ws, Event(type="pong"))
            except ValueError:
                await s.hub.send(ws, Event(type="error", message="Comando inválido"))
    except KeyError:
        s.hub.discard(ws)
        await ws.close(code=1003)
    except (WebSocketDisconnect, TimeoutError):
        pass
    finally:
        if ws in s.hub.clients["mobile"]:
            s.hub.discard(ws)
            if not s.session.valid(token):
                await ws.close(code=4001)
        await s.hub.broadcast(
            Event(type="mobile.disconnected", batch_id=batch_id, count=len(s.hub.clients["mobile"]))
        )
