"""Signed split downloads (PII run G8, 2026-10-20): the token IS the authorisation.

``GET /api/v1/downloads/{token}`` streams the split ``POST /versions/{id}/splits/{split}/
download-url`` signed (``services/split_download.py``). No MCP tool calls it: the tool returns the
URL and the client fetches it directly, so the bytes never pass through the MCP transport (the
ledger exempts it with that reason).
"""

from __future__ import annotations

import uuid
from typing import Any

from fastapi import APIRouter, Depends
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, Response, StreamingResponse
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.background import BackgroundTask

from ....core.database import get_db, get_sync_db
from ....core.storage import tmp_dir
from ....schemas.answers_common import file_answer
from ....services import split_download, version_read_service

router = APIRouter(prefix="/api/v1/downloads", tags=["downloads"])


@router.get(
    "/{token}",
    response_model=None,
    response_class=Response,
    responses={
        200: file_answer(
            "application/vnd.apache.parquet",
            "application/x-ndjson",
            reason="file download: a split's Parquet file, or a result table as JSON lines",
        )
    },
)
async def download_split(token: str, db: AsyncSession = Depends(get_db)) -> Any:
    payload = split_download.verify(token)
    if "k" in payload:  # 017 FR-017.58: a result table, rebuilt from what is stored
        from ....services.behaviour import results

        rows = await results.full_table(db, str(payload["k"]), str(payload["i"]), payload["o"])
        return StreamingResponse(
            split_download.result_jsonl(rows),
            media_type="application/x-ndjson",
            headers={
                "Content-Disposition": f'attachment; filename="{payload["k"]}-{payload["i"]}.jsonl"'
            },
        )
    version = await version_read_service.get_version_row(db, str(payload["v"]))
    if "p" in payload:  # FU-7a gap (af): the file a publish pushed, re-resolved and served whole
        publish_id, split = str(payload["p"]), str(payload["s"])

        def find() -> dict[str, Any]:
            with get_sync_db() as session:
                return split_download.published_file(session, version, split, publish_id)

        published = await run_in_threadpool(find)
        return FileResponse(
            published["path"],
            media_type="application/vnd.apache.parquet",
            filename=f"{version.id}-{payload['s']}-{publish_id}.parquet",
        )
    path = split_download.split_file(version, payload)
    name = f"{version.id}-{payload['s']}"
    if payload["f"] == "jsonl":
        return StreamingResponse(
            split_download.jsonl(path, payload["c"]),
            media_type="application/x-ndjson",
            headers={"Content-Disposition": f'attachment; filename="{name}.jsonl"'},
        )
    out_dir = tmp_dir() / "downloads"
    out_dir.mkdir(parents=True, exist_ok=True)
    out = out_dir / f"{uuid.uuid4().hex}.parquet"
    served = await run_in_threadpool(split_download.parquet, path, payload["c"], out)
    cleanup = BackgroundTask(out.unlink, missing_ok=True) if served == out else None
    return FileResponse(
        served,
        media_type="application/vnd.apache.parquet",
        filename=f"{name}.parquet",
        background=cleanup,
    )
