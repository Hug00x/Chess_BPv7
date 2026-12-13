"""Aplicação FastAPI do backend de um jogador.

Só o browser do próprio jogador fala com este servidor. As jogadas para o
adversário saem exclusivamente pelo BPA local, em bundles.
"""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

from fastapi import APIRouter, FastAPI, HTTPException, Request, Response, WebSocket
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from starlette.websockets import WebSocketDisconnect

from dtn_chess.game.errors import GameCommandError
from dtn_chess.game.model import OutboxKey
from dtn_chess.runtime import Runtime
from dtn_chess.settings import MAX_BUNDLE_LIFETIME_MS, MIN_BUNDLE_LIFETIME_MS, Settings

HTTP_CONFLICT = 409
HTTP_NOT_FOUND = 404
HTTP_UNPROCESSABLE = 422
CBOR_MEDIA_TYPE = "application/cbor"
UCI_MAX_LENGTH = 5


class MoveRequest(BaseModel):
    uci: str = Field(min_length=4, max_length=UCI_MAX_LENGTH)


class ResendRequest(BaseModel):
    message_key: str


class SettingsRequest(BaseModel):
    bundle_lifetime_ms: int = Field(ge=MIN_BUNDLE_LIFETIME_MS, le=MAX_BUNDLE_LIFETIME_MS)


class RawPayloadRequest(BaseModel):
    payload: dict[str, Any]


def create_app(settings: Settings) -> FastAPI:
    runtime = Runtime(settings)

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        await runtime.start()
        try:
            yield
        finally:
            await runtime.stop()

    app = FastAPI(title=f"DTN Chess ({settings.node_name})", lifespan=lifespan)
    app.state.runtime = runtime
    app.add_exception_handler(GameCommandError, _command_error)
    app.include_router(_api_router())
    if settings.test_hooks_enabled:
        app.include_router(_test_router())
    if settings.static_dir and settings.static_dir.is_dir():
        app.mount("/", StaticFiles(directory=settings.static_dir, html=True), name="frontend")
    return app


def _runtime(request: Request) -> Runtime:
    return request.app.state.runtime


async def _command_error(_: Request, error: Exception) -> JSONResponse:
    return JSONResponse(status_code=HTTP_CONFLICT, content={"detail": str(error)})


def _api_router() -> APIRouter:
    router = APIRouter(prefix="/api")

    @router.get("/config")
    async def config(request: Request) -> dict[str, Any]:
        return _runtime(request).view.config()

    @router.get("/state")
    async def state(request: Request) -> dict[str, Any]:
        return _runtime(request).view.snapshot()

    @router.post("/games")
    async def new_game(request: Request) -> dict[str, Any]:
        game = await _runtime(request).service.start_new_game()
        return {"game_id": game.game_id, "status": game.status.value}

    @router.post("/moves")
    async def play(request: Request, body: MoveRequest) -> dict[str, Any]:
        move = await _runtime(request).service.play_move(body.uci)
        return {"move_id": move.move_id, "seq": move.seq, "san": move.san, "fen": move.fen_after}

    @router.post("/messages/resend")
    async def resend(request: Request, body: ResendRequest) -> dict[str, Any]:
        try:
            key = OutboxKey.parse(body.message_key)
        except ValueError as error:
            raise HTTPException(HTTP_UNPROCESSABLE, str(error)) from error
        transmission = await _runtime(request).service.resend(key)
        if transmission is None:
            return {"submitted": False}
        return {
            "submitted": True,
            "bundle_id": transmission.bundle_id,
            "attempt": transmission.attempt,
        }

    @router.put("/settings")
    async def update_settings(request: Request, body: SettingsRequest) -> dict[str, Any]:
        await _runtime(request).service.set_bundle_lifetime(body.bundle_lifetime_ms)
        _runtime(request).hub.state_changed()
        return {"bundle_lifetime_ms": body.bundle_lifetime_ms}

    @router.get("/events")
    async def events(
        request: Request, after_id: int = 0, limit: int | None = None
    ) -> list[dict[str, Any]]:
        return _runtime(request).view.events(after_id=after_id, limit=limit)

    @router.get("/bundles")
    async def bundles(request: Request) -> list[dict[str, Any]]:
        return _runtime(request).view.bundles()

    @router.get("/inspect")
    async def inspect(request: Request, bundle_id: str) -> dict[str, Any]:
        return _runtime(request).view.inspect(bundle_id)

    @router.get("/raw")
    async def raw(request: Request, bundle_id: str, observation: str) -> Response:
        cbor = _runtime(request).view.raw(bundle_id, observation)
        if cbor is None:
            raise HTTPException(HTTP_NOT_FOUND, "Sem bytes capturados para este bundle")
        filename = _safe_filename(bundle_id) + ".cbor"
        return Response(
            content=cbor,
            media_type=CBOR_MEDIA_TYPE,
            headers={"Content-Disposition": f'attachment; filename="{filename}"'},
        )

    @router.get("/audit")
    async def audit(request: Request, game_id: str | None = None) -> dict[str, Any]:
        view = _runtime(request).view
        target = game_id or view.current_game_id()
        report = view.audit(target) if target else None
        if report is None:
            raise HTTPException(HTTP_NOT_FOUND, "Partida desconhecida")
        return report

    @router.websocket("/live")
    async def live(websocket: WebSocket) -> None:
        runtime: Runtime = websocket.app.state.runtime
        await websocket.accept()
        queue = runtime.hub.connect()
        try:
            await websocket.send_json(
                {
                    "type": "hello",
                    "state": runtime.view.snapshot(),
                    "events": runtime.view.events(),
                }
            )
            while True:
                await websocket.send_json(await queue.get())
        except (WebSocketDisconnect, RuntimeError, OSError):
            # O browser fechou a página ou perdeu a ligação.
            pass
        finally:
            runtime.hub.disconnect(queue)

    return router


def _test_router() -> APIRouter:
    """Instrumentação explícita para T4b/T4c; só existe com TEST_HOOKS=1."""
    router = APIRouter(prefix="/api/test")

    @router.post("/drop-next-ack")
    async def drop_next_ack(request: Request) -> dict[str, Any]:
        await _runtime(request).service.drop_next_ack()
        return {"armed": True}

    @router.post("/send-raw")
    async def send_raw(request: Request, body: RawPayloadRequest) -> dict[str, Any]:
        payload = json.dumps(body.payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
        transmission = await _runtime(request).service.send_raw(payload)
        if transmission is None:
            return {"submitted": False}
        return {"submitted": True, "bundle_id": transmission.bundle_id}

    return router


def _safe_filename(bundle_id: str) -> str:
    return "".join(char if char.isalnum() or char in "-_." else "_" for char in bundle_id)
