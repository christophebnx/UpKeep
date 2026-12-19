"""The voice memo upload (S1, docs/ui-spec.md "S1 — "; D-290 to D-294): `POST /memo-vocal`, multipart,
the one exception to JSON-only bodies. The audio goes to aiport and is dropped; the answer is the memo
form and, on success, the text field with the transcription appended. Refusals re-render `200`
(D-050). 404 without a transcription profile.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import HTMLResponse

from upkeep.domain import stt as rules
from upkeep.domain.ai_answer import TEXT_MAX
from upkeep.domain.vocabulary import RAW_INPUT_SUBJECTS
from upkeep.services import voice_memo as service
from upkeep.services.stt import Transcript
from upkeep.services.voice_memo import TranscriptionError, VoiceMemo
from upkeep.web import requests
from upkeep.web.ai import CAPTURE_BODY_MAX, require_stt, voice_memo
from upkeep.web.auth import device_user
from upkeep.web.display import Display
from upkeep.web.forms import NO_ERRORS
from upkeep.web.rendering import render
from upkeep.web.security import UPLOAD_PATH
from upkeep.web.uploads import read_voice_memo

router = APIRouter(dependencies=[Depends(require_stt)])


def _answer(
    request: Request, context: dict[str, Any], message: str, kind: str, merged: str | None
) -> HTMLResponse:
    values = {**context, "message": message, "kind": kind, "merged": merged, "errors": NO_ERRORS}
    return render(request, "voice_memo_answer.html", values)


@router.post(UPLOAD_PATH, response_class=HTMLResponse)
async def transcribe_memo(request: Request) -> HTMLResponse:
    """Transcribe the uploaded memo → the memo form (and the merged text field on success)."""
    memo, fields = await read_voice_memo(request)
    subject = fields.get("cible")
    if subject not in RAW_INPUT_SUBJECTS:
        raise HTTPException(status_code=422)
    existing = fields.get("text", "")[:CAPTURE_BODY_MAX]
    context = {"voice_memo": await run_in_threadpool(voice_memo, request, subject)}
    try:
        transcript = await run_in_threadpool(_transcribe, request, memo)
    except TranscriptionError as error:
        size = Display(request.app.state.catalog).file_size(error.max_bytes or rules.FILE_MAX_BYTES)
        message = requests.text(request, f"ai_input.error.{error.code}", size=size)
        return _answer(request, context, message, "error", None)
    merged = rules.appended(existing, transcript.text)
    if len(merged) > TEXT_MAX:
        message = requests.text(request, "voice_memo.done_too_long", max=TEXT_MAX)
    else:
        message = requests.text(request, "voice_memo.done")
    return _answer(request, context, message, "ok", merged)


def _transcribe(request: Request, memo: VoiceMemo | None) -> Transcript:
    if memo is None:
        raise TranscriptionError(rules.NO_FILE)
    return service.transcribe(requests.aiport(request), device_user(request), memo)
