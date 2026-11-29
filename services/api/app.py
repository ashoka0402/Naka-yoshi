"""Local development or single-owner authenticated reverse-proxy deployment."""

import asyncio
import importlib.util
import os
import secrets
import time
from contextlib import asynccontextmanager, suppress
from dataclasses import dataclass
from typing import Literal

from fastapi import FastAPI, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from pydantic import Field, ValidationError, field_validator

from services.room.adapters.resilient import ResilientPipeline
from services.room.controller import RoomController
from services.room.media.config import MediaConfig
from services.room.protocol import CLIENT_EVENT, FriendId, Strict
from services.room.routing import IDS
from services.room.runtime import RoomRuntime, SlowConsumer

from .security import LOCAL_ORIGINS, Security, TokenBucket

ORIGINS = LOCAL_ORIGINS
MAX_ROOMS = 1


class CreateRoom(Strict):
    request_id: str = Field(min_length=16, max_length=80)
    profile: Literal["local_fixture", "local_pipeline"] = "local_fixture"
    transport: Literal["diagnostic", "livekit"] = "diagnostic"
    participants: list[FriendId] = Field(
        default_factory=lambda: list(IDS), min_length=1, max_length=4
    )

    @field_validator("participants")
    @classmethod
    def unique_participants(cls, value):
        if len(set(value)) != len(value):
            raise ValueError("duplicate_participant")
        return [friend for friend in IDS if friend in value]


class Ticket(Strict):
    token: str = Field(min_length=1, max_length=120)


@dataclass
class Session:
    controller: RoomController
    token: str
    request_id: str
    created: float
    transport: str = "diagnostic"
    media_config: MediaConfig | None = None
    pipeline: object | None = None
    used: bool = False
    runtime: RoomRuntime | None = None


rooms: dict[str, Session] = {}
local_pipeline = None


@asynccontextmanager
async def lifespan(app: FastAPI):
    global local_pipeline
    app.state.security = Security.from_environment()
    try:
        if os.getenv("NAKAYOSHI_PREWARM") == "1":
            from services.room.adapters.local import LocalPipeline

            local_pipeline = LocalPipeline()
            await local_pipeline.warm()
        yield
    finally:
        for session in list(rooms.values()):
            if session.runtime:
                await session.runtime.close()
        rooms.clear()
        local_pipeline = None


app = FastAPI(
    title="Nakayoshi", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=sorted(ORIGINS),
    allow_methods=["GET", "POST"],
    allow_headers=["content-type"],
)


@app.middleware("http")
async def no_cache_api(request: Request, call_next):
    response = await call_next(request)
    response.headers["Cache-Control"] = "no-store"
    return response


@app.get("/health")
async def health():
    return {
        "ok": True,
        "deployment": app.state.security.deployed,
        "profile": "local_fixture",
        "inference": "prerecorded",
        "local_pipeline_warmed": bool(local_pipeline and local_pipeline.models is not None),
        "prediction_enabled": os.getenv("NAKAYOSHI_DISABLE_PREDICTION") != "1",
        "external_audio": False,
        "external_text": False,
        "billable_inference": False,
        "transports": ["diagnostic", "livekit"],
    }


@app.post("/v1/rooms", status_code=201)
async def create_room(body: CreateRoom, request: Request):
    if not request.app.state.security.allows(request.headers):
        raise HTTPException(403, "access_denied")
    global local_pipeline
    if request.app.state.security.deployed and body.transport == "livekit":
        raise HTTPException(422, "deployment_requires_diagnostic_transport")
    if body.profile == "local_pipeline" and body.transport != "diagnostic":
        raise HTTPException(422, "local_pipeline_requires_diagnostic_transport")
    if body.transport == "livekit" and tuple(body.participants) != IDS:
        raise HTTPException(422, "custom_roster_requires_diagnostic_transport")
    media_config = None
    if body.transport == "livekit":
        try:
            if importlib.util.find_spec("livekit.rtc") is None:
                raise ValueError("livekit_sdk_not_installed")
            media_config = MediaConfig.from_environment()
        except (ValueError, ModuleNotFoundError) as error:
            raise HTTPException(503, "local_livekit_not_configured") from error
    now = time.monotonic()
    for room, session in list(rooms.items()):
        if not session.used and now - session.created > 120:
            rooms.pop(room)
    for session in rooms.values():
        if session.request_id == body.request_id and not session.used:
            if (
                session.transport != body.transport or session.controller.profile != body.profile
                or session.controller.participants != tuple(body.participants)
            ):
                raise HTTPException(409, "request_transport_conflict")
            return join_response(session)
    if len(rooms) >= MAX_ROOMS:
        raise HTTPException(409, "one_local_room_at_a_time")
    pipeline = None
    if body.profile == "local_pipeline":
        try:
            from services.room.adapters.local import LocalPipeline

            if local_pipeline is None:
                local_pipeline = LocalPipeline()
            pipeline = ResilientPipeline(local_pipeline)
        except (ValueError, ImportError) as error:
            raise HTTPException(503, "local_pipeline_not_configured") from error
    room, incarnation = secrets.token_urlsafe(18), secrets.token_urlsafe(12)
    session = Session(
        RoomController(room, incarnation, participants=tuple(body.participants)),
        secrets.token_urlsafe(32),
        body.request_id,
        now,
        body.transport,
        media_config,
        pipeline,
    )
    session.controller.profile = body.profile
    rooms[room] = session
    return join_response(session)


def join_response(session: Session) -> dict:
    c = session.controller
    result = {
        "room": c.room,
        "incarnation": c.incarnation,
        "token": session.token,
        "profile": c.profile,
        "transport": session.transport,
        "participants": list(c.participants),
    }
    if session.media_config:
        result["media"] = session.media_config.browser_join(c.room, c.incarnation)
    return result


@app.websocket("/v1/rooms/{room}/stream")
async def room_stream(websocket: WebSocket, room: str):
    security = websocket.app.state.security
    if not security.allows(websocket.headers, socket=True):
        await websocket.close(code=1008, reason="origin_not_allowed")
        return
    protocols = {p.strip() for p in websocket.headers.get("sec-websocket-protocol", "").split(",")}
    if "agf.v1" not in protocols:
        await websocket.close(code=1008, reason="unsupported_protocol")
        return
    session = rooms.get(room)
    if not session or session.used or time.monotonic() - session.created > 120:
        await websocket.close(code=1008, reason="join_expired")
        return
    await websocket.accept(subprotocol="agf.v1")
    authenticated = False
    runtime = None
    try:
        # Tickets are never query parameters or URL/access-log material.
        auth = await asyncio.wait_for(websocket.receive_json(), timeout=5)
        if not (
            isinstance(auth, dict)
            and set(auth) == {"type", "token"}
            and auth.get("type") == "authenticate"
            and isinstance(auth.get("token"), str)
            and secrets.compare_digest(auth["token"], session.token)
        ):
            await websocket.close(code=1008, reason="invalid_ticket")
            return
        # Recheck after await: only one of two competing sockets can consume a ticket.
        if (
            session.used or rooms.get(room) is not session
            or time.monotonic() - session.created > 120
        ):
            await websocket.close(code=1008, reason="ticket_consumed")
            return
        session.used = authenticated = True
        session.token = ""
        if session.media_config:
            from services.room.livekit_runtime import LiveKitRuntime

            runtime = LiveKitRuntime(session.controller, websocket, session.media_config)
        else:
            runtime = RoomRuntime(session.controller, websocket, session.pipeline)
        session.runtime = runtime
        await runtime.start()
        connected_at = time.monotonic()
        audio_rate = TokenBucket(75, 150, connected_at)
        control_rate = TokenBucket(30, 60, connected_at)
        while not runtime.closed:
            if security.deployed and time.monotonic() - connected_at >= 3600:
                await websocket.close(code=1008, reason="room_duration_limit")
                break
            if any(task.done() for task in runtime.background):
                raise SlowConsumer("transport_failed")
            try:
                incoming = await asyncio.wait_for(websocket.receive(), timeout=1)
            except TimeoutError:
                continue
            if incoming["type"] == "websocket.disconnect":
                break
            if incoming.get("bytes") is not None:
                if security.deployed and not audio_rate.take(time.monotonic()):
                    await websocket.close(code=1008, reason="audio_rate_limit")
                    break
                if session.transport != "diagnostic":
                    await websocket.close(code=1008, reason="mic_uses_webrtc_only")
                    break
                pcm = incoming["bytes"]
                if len(pcm) != 960:
                    await websocket.close(code=1009, reason="invalid_mic_frame")
                    break
                if not session.controller.muted:
                    runtime.push_input(pcm)
                continue
            if security.deployed and not control_rate.take(time.monotonic()):
                await websocket.close(code=1008, reason="event_rate_limit")
                break
            raw = incoming.get("text", "")
            if len(raw) > 8192:
                await websocket.close(code=1009, reason="event_too_large")
                break
            try:
                event = CLIENT_EVENT.validate_json(raw)
            except ValidationError:
                runtime.event("diagnostic", {"code": "invalid_event"})
                continue
            runtime.dispatch(event)
    except Exception:
        with suppress(RuntimeError):
            await websocket.close(code=1011, reason="local_room_closed")
    finally:
        if runtime:
            with suppress(Exception):
                await asyncio.wait_for(runtime.close(), timeout=12)
        if authenticated:
            rooms.pop(room, None)
        with suppress(RuntimeError, WebSocketDisconnect):
            await websocket.close(code=1000)


@app.post("/v1/rooms/{room}/abandon", status_code=204)
async def abandon_room(room: str, body: Ticket, request: Request):
    if not request.app.state.security.allows(request.headers):
        raise HTTPException(403, "access_denied")
    session = rooms.get(room)
    if session and not session.used and secrets.compare_digest(session.token, body.token):
        rooms.pop(room, None)
