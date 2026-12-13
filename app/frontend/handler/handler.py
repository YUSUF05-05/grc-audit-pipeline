"""Browser-facing HTTP routes for Handler."""

import asyncio
from typing import Annotated
from uuid import uuid4

from fastapi import APIRouter, Body, HTTPException
from pydantic import JsonValue

from model.src.stream import Request

from .worker import Handler


def create_router(handler: Handler) -> APIRouter:
    router = APIRouter()

    @router.post("/jobs", status_code=202)
    async def submit_job(
        operation: Annotated[str, Body()], payload: Annotated[JsonValue, Body()] = None,
    ) -> dict[str, str]:
        request = Request(
            request_id=uuid4().hex,
            job_id=uuid4().hex,
            src="handler",
            dest="orchestrator",
            operation=operation,
            action="process",
        )
        acceptance, _ = await asyncio.to_thread(handler.submit, request, payload)
        if acceptance.kind != "accepted":
            status_code = 400 if acceptance.code == "unsupported_operation" else 503
            raise HTTPException(status_code=status_code, detail=acceptance.message or "Job could not be queued.")

        return {"job_id": acceptance.job_id}

    async def query(job_id: str, operation: str, label: str) -> JsonValue:
        request = Request(
            request_id=uuid4().hex,
            job_id=job_id,
            src="handler",
            dest="api",
            operation=operation,
            action="process",
        )
        acceptance, pending = await asyncio.to_thread(handler.submit, request)
        if acceptance.kind != "accepted":
            raise HTTPException(status_code=503, detail=acceptance.message or f"{label} request could not be queued.")

        reply = await asyncio.wrap_future(pending)
        if reply.kind == "error":
            raise HTTPException(status_code=502, detail=reply.message or f"{label} request failed.")

        try:
            return await asyncio.to_thread(handler.read, reply)
        except (KeyError, ValueError) as error:
            raise HTTPException(status_code=502, detail="Could not read the database response.") from error

    @router.get("/jobs/{job_id}/status")
    async def status(job_id: str) -> dict[str, str | None]:
        payload = await query(job_id, "get_status", "Status")
        if not isinstance(payload, dict):
            raise HTTPException(status_code=502, detail="The database did not return job progress.")

        response = {
            "job_id": job_id,
            "step": payload.get("step"),
            "worker_type": payload.get("worker_type"),
            "phase": payload.get("phase"),
        }
        if "message" in payload:
            response["message"] = payload["message"]
        return response

    @router.get("/jobs/{job_id}/result")
    async def result(job_id: str) -> dict[str, JsonValue]:
        saved = await query(job_id, "get_result", "Result")
        if saved is None:
            raise HTTPException(status_code=404, detail="No final result has been recorded for this job.")
        if not isinstance(saved, dict) or saved.get("kind") not in ("result", "error"):
            raise HTTPException(status_code=502, detail="The database did not return a final job result.")

        return {
            "job_id": job_id,
            "kind": saved["kind"],
            "code": saved.get("code"),
            "message": saved.get("message"),
            "payload": saved.get("payload"),
        }

    return router
