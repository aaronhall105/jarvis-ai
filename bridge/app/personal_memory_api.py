"""Authenticated personal memory API."""

import asyncio

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from .memory_engine import MemoryError
from .personal_memory_service import (
    PersonalMemoryService,
    PersonalMemoryAccessDenied,
)
from .personal_request_auth import (
    PersonalRequestVerifier,
    RequestAuthenticationError,
)


class PersonalSearchPayload(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
        strict=True,
    )

    query: str = Field(
        min_length=1,
        max_length=500,
    )

    limit: int = Field(
        default=8,
        ge=1,
        le=20,
    )


class PersonalSavePayload(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
        strict=True,
    )

    category: str = Field(
        min_length=1,
        max_length=50,
    )

    subject: str = Field(
        min_length=1,
        max_length=150,
    )

    content: str = Field(
        min_length=1,
        max_length=2000,
    )


class PersonalListPayload(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
        strict=True,
    )

    limit: int = Field(
        default=20,
        ge=1,
        le=100,
    )

    before_id: int | None = Field(
        default=None,
        gt=0,
        le=9223372036854775807,
    )


class PersonalContextPayload(BaseModel):
    model_config = ConfigDict(
        strict=True,
        extra="forbid",
    )

    query: str = Field(
        min_length=1,
        max_length=500,
    )


class PersonalExactPayload(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
        strict=True,
    )

    subject: str = Field(
        min_length=1,
        max_length=150,
    )

    category: str | None = Field(
        default=None,
        min_length=1,
        max_length=50,
    )


class PersonalRetirePayload(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
        strict=True,
    )

    memory_id: int = Field(gt=0)

    expected_updated_at: str = Field(
        min_length=1,
        max_length=64,
    )


class PersonalUpdatePayload(PersonalRetirePayload):
    content: str = Field(
        min_length=1,
        max_length=2000,
    )


def create_personal_memory_router(
    service: PersonalMemoryService,
    verifier: PersonalRequestVerifier,
) -> APIRouter:

    if verifier.replay_store is None:
        raise ValueError("Persistent replay protection is required.")

    router = APIRouter(
        prefix="/api/personal/v1/memory",
        tags=["personal-memory"],
    )

    async def authenticate(request, operation):
        import json

        body = bytearray()

        async for chunk in request.stream():
            if len(body) + len(chunk) > 32768:
                raise HTTPException(
                    status_code=413,
                    detail="Request too large.",
                )

            body.extend(chunk)

        try:
            envelope = json.loads(body)

            principal = await asyncio.to_thread(
                verifier.verify,
                envelope,
                operation,
            )

        except (
            ValueError,
            UnicodeError,
            RecursionError,
            RequestAuthenticationError,
        ):
            raise HTTPException(
                status_code=403,
                detail="Personal request denied.",
            ) from None

        return principal, envelope["payload"]

    @router.post("/search")
    async def search(request: Request):
        principal, payload = await authenticate(
            request,
            "memory.search",
        )

        try:
            data = PersonalSearchPayload.model_validate(payload)

            result = await service.search(
                principal,
                query=data.query,
                limit=data.limit,
            )

        except PersonalMemoryAccessDenied:
            raise HTTPException(
                status_code=403,
                detail="Personal access denied.",
            ) from None

        except (ValidationError, ValueError):
            raise HTTPException(
                status_code=422,
                detail="Invalid search request.",
            ) from None

        from fastapi.responses import JSONResponse

        return JSONResponse(
            result,
            headers={"Cache-Control": "no-store"},
        )

    @router.post("/save")
    async def save(request: Request):
        principal, payload = await authenticate(
            request,
            "memory.save",
        )

        try:
            data = PersonalSavePayload.model_validate(payload)

            result = await service.save(
                principal,
                category=data.category,
                subject=data.subject,
                content=data.content,
            )

        except PersonalMemoryAccessDenied:
            raise HTTPException(
                status_code=403,
                detail="Personal access denied.",
            ) from None

        except (ValidationError, ValueError, MemoryError):
            raise HTTPException(
                status_code=422,
                detail="Memory could not be saved.",
            ) from None

        from fastapi.responses import JSONResponse

        return JSONResponse(
            result,
            headers={"Cache-Control": "no-store"},
        )

    async def management_operation(
        request,
        operation,
        model,
        handler,
    ):
        principal, payload = await authenticate(
            request,
            operation,
        )

        try:
            data = model.model_validate(payload)

            result = await handler(
                principal,
                **data.model_dump(),
            )

        except PersonalMemoryAccessDenied:
            raise HTTPException(
                status_code=403,
                detail="Personal access denied.",
            ) from None

        except (ValidationError, ValueError, MemoryError):
            raise HTTPException(
                status_code=422,
                detail="Memory operation could not be completed.",
            ) from None

        from fastapi.responses import JSONResponse

        return JSONResponse(
            result,
            headers={"Cache-Control": "no-store"},
        )

    @router.post("/context")
    async def contextual_search(request: Request):
        return await management_operation(
            request,
            "memory.context",
            PersonalContextPayload,
            service.contextual_search,
        )

    @router.post("/list")
    async def list_memories(request: Request):
        return await management_operation(
            request,
            "memory.list",
            PersonalListPayload,
            service.list_memories,
        )

    @router.post("/exact")
    async def find_exact(request: Request):
        return await management_operation(
            request,
            "memory.exact",
            PersonalExactPayload,
            service.find_exact,
        )

    @router.post("/update")
    async def update_memory(request: Request):
        return await management_operation(
            request,
            "memory.update",
            PersonalUpdatePayload,
            service.update,
        )

    @router.post("/retire")
    async def retire_memory(request: Request):
        return await management_operation(
            request,
            "memory.retire",
            PersonalRetirePayload,
            service.retire,
        )

    return router
