"""Per-request AI visibility (A2a, D-203): the live gateway is asked on every request, so a saved
connection shows or hides the features at once. `require_llm` is the router dependency of the AI
routes (404 when AI is off: absent, not hidden); `ai_features` is the template global."""

from __future__ import annotations

from dataclasses import dataclass

from fastapi import HTTPException, Request

from upkeep.services.ai_connection import AiClients, Gateway
from upkeep.web.auth import device_user

DEFAULT_TIMEOUT_S = 60
DEFAULT_STT_TIMEOUT_S = 180


@dataclass(frozen=True)
class AiFeatures:
    """Which AI features the effective connection allows."""

    text_meal: bool = False
    audio_session: bool = False


def gateway(request: Request) -> Gateway:
    """The app's AI gateway."""
    gateway_: Gateway = request.app.state.ai
    return gateway_


def clients_of(request: Request) -> AiClients | None:
    """The clients in force for the request's user, or None (AI off, or no paired device)."""
    device = getattr(request.state, "device", None)
    if device is None:
        return None
    return gateway(request).clients(device_user(request))


def require_llm(request: Request) -> AiClients:
    """The clients, or a 404: the feature is absent without a connection."""
    clients = clients_of(request)
    if clients is None:
        raise HTTPException(status_code=404)
    return clients


def require_audio(request: Request) -> AiClients:
    """The clients with a speech-to-text adapter, or a 404: the dictation is absent without one."""
    clients = require_llm(request)
    if clients.stt is None:
        raise HTTPException(status_code=404)
    return clients


def ai_features(request: Request) -> AiFeatures:
    """The features available now (template global, called with the request)."""
    clients = clients_of(request)
    if clients is None:
        return AiFeatures()
    return AiFeatures(text_meal=True, audio_session=clients.stt is not None)


def stt_timeout_s(request: Request) -> int:
    """The effective speech-to-text timeout in seconds."""
    clients = clients_of(request)
    return clients.connection.stt_timeout_seconds if clients else DEFAULT_STT_TIMEOUT_S


def llm_timeout_s(request: Request) -> int:
    """The effective model timeout in seconds (the htmx long-wait budget reads it)."""
    clients = clients_of(request)
    return clients.connection.timeout_seconds if clients else DEFAULT_TIMEOUT_S
