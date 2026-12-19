"""In-memory multipart parsing of the voice memo upload (S1, D-291).

Starlette's own parser spools a part above 1 MiB to a temporary file; here the spool limit is the
upload cap, so the audio is never written to disk. The body is the security middleware's bounded
in-memory replay.
"""

from __future__ import annotations

from fastapi import HTTPException, Request
from starlette.datastructures import UploadFile
from starlette.formparsers import MultiPartException, MultiPartParser

from upkeep.services.voice_memo import VoiceMemo
from upkeep.web.ai import CAPTURE_BODY_MAX
from upkeep.web.security import MAX_UPLOAD_BYTES

FILE_FIELD = "file"
MAX_FIELDS = 2
FIELD_PART_MAX = CAPTURE_BODY_MAX * 4


class MemoryMultiPartParser(MultiPartParser):
    """The Starlette parser whose file spool never rolls over to disk."""

    spool_max_size = MAX_UPLOAD_BYTES


async def read_voice_memo(request: Request) -> tuple[VoiceMemo | None, dict[str, str]]:
    """The `file` part (None when absent) and the text fields of the upload; a body that is not
    valid multipart, or has more than one file or two fields, is a 422."""
    if not request.headers.get("content-type", "").lower().startswith("multipart/form-data"):
        raise HTTPException(status_code=422)
    parser = MemoryMultiPartParser(
        request.headers, request.stream(), max_files=1, max_fields=MAX_FIELDS, max_part_size=FIELD_PART_MAX
    )
    try:
        form = await parser.parse()
    except MultiPartException:
        raise HTTPException(status_code=422) from None
    try:
        fields = {name: value for name, value in form.items() if isinstance(value, str)}
        upload = form.get(FILE_FIELD)
        if not isinstance(upload, UploadFile):
            return None, fields
        data = await upload.read()
        return VoiceMemo(data, upload.content_type, upload.filename), fields
    finally:
        await form.close()
