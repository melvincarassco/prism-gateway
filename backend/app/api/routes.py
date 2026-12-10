import json
import time
import uuid
from collections.abc import AsyncIterator
from typing import Annotated

from fastapi import APIRouter, Depends, Header, HTTPException, Request, Response
from fastapi.responses import JSONResponse, StreamingResponse
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest

from backend.app.core.schemas import (
    ChatCompletionRequest,
    DeltaContent,
    StreamChoice,
    StreamChunk,
)
from backend.app.policies.rate_limiter import BudgetExceededError, RateLimitExceededError
from backend.app.routing.router import AllTargetsFailedError, GatewayRouter, RouteNotFoundError

router = APIRouter()


def get_gateway_router(request: Request) -> GatewayRouter:
    return request.app.state.gateway_router  # type: ignore[no-any-return]


def get_tenant_id(x_tenant_id: str = Header(default="default", alias="X-Tenant-ID")) -> str:
    return x_tenant_id.strip() or "default"


@router.get("/healthz", tags=["ops"])
async def healthz() -> dict[str, str]:
    return {"status": "ok"}


@router.get("/readyz", tags=["ops"])
async def readyz(
    gw: Annotated[GatewayRouter, Depends(get_gateway_router)],
) -> dict[str, object]:
    return {
        "status": "ready",
        "routes_loaded": len(gw.list_routes()),
        "circuits": [c.model_dump() for c in gw.circuit_snapshots()],
    }


@router.get("/metrics", tags=["ops"])
async def metrics() -> Response:
    return Response(content=generate_latest(), media_type=CONTENT_TYPE_LATEST)


@router.get("/v1/models", tags=["openai"])
async def list_models(
    gw: Annotated[GatewayRouter, Depends(get_gateway_router)],
) -> dict[str, object]:
    return {
        "object": "list",
        "data": [
            {
                "id": route.alias,
                "object": "model",
                "owned_by": "prism-gateway",
                "strategy": route.strategy,
            }
            for route in gw.list_routes()
        ],
    }


@router.post("/v1/chat/completions", tags=["openai"], response_model=None)
async def chat_completions(
    payload: ChatCompletionRequest,
    gw: Annotated[GatewayRouter, Depends(get_gateway_router)],
    tenant_id: Annotated[str, Depends(get_tenant_id)],
) -> Response:
    if payload.stream:
        return await _handle_stream(payload=payload, gw=gw, tenant_id=tenant_id)

    try:
        result = await gw.complete(request=payload, tenant_id=tenant_id)
    except RouteNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except RateLimitExceededError as exc:
        return JSONResponse(
            status_code=429,
            content={"detail": str(exc)},
            headers={"Retry-After": str(int(exc.retry_after_seconds) + 1)},
        )
    except BudgetExceededError as exc:
        raise HTTPException(status_code=402, detail=str(exc)) from exc
    except AllTargetsFailedError as exc:
        return JSONResponse(
            status_code=502,
            content={
                "detail": str(exc),
                "attempts": [a.model_dump() for a in exc.attempts],
            },
        )

    headers = {}
    if result.gateway is not None:
        headers["X-Cache"] = "HIT" if result.gateway.cache_hit else "MISS"
        headers["X-Provider-Used"] = result.gateway.provider_used
        headers["X-Target-Used"] = result.gateway.target_used
        headers["X-Fallback-Triggered"] = str(result.gateway.fallback_triggered).lower()

    return JSONResponse(content=result.model_dump(), headers=headers)


async def _handle_stream(
    payload: ChatCompletionRequest,
    gw: GatewayRouter,
    tenant_id: str,
) -> StreamingResponse:
    chunk_id = f"chatcmpl-{uuid.uuid4().hex[:24]}"
    created = int(time.time())

    async def sse_generator() -> AsyncIterator[str]:
        try:
            first = True
            async for token, _target in gw.stream(request=payload, tenant_id=tenant_id):
                delta = DeltaContent(role="assistant" if first else None, content=token)
                first = False
                chunk = StreamChunk(
                    id=chunk_id,
                    created=created,
                    model=payload.model,
                    choices=[StreamChoice(delta=delta)],
                )
                yield f"data: {chunk.model_dump_json()}\n\n"

            done_chunk = StreamChunk(
                id=chunk_id,
                created=created,
                model=payload.model,
                choices=[StreamChoice(delta=DeltaContent(), finish_reason="stop")],
            )
            yield f"data: {done_chunk.model_dump_json()}\n\n"
            yield "data: [DONE]\n\n"
        except (
            RouteNotFoundError,
            RateLimitExceededError,
            BudgetExceededError,
            AllTargetsFailedError,
        ) as exc:
            yield f"data: {json.dumps({'error': {'message': str(exc)}})}\n\n"
            yield "data: [DONE]\n\n"

    return StreamingResponse(sse_generator(), media_type="text/event-stream")


@router.get("/admin/routes", tags=["admin"])
async def admin_routes(
    gw: Annotated[GatewayRouter, Depends(get_gateway_router)],
) -> list[dict[str, object]]:
    return [r.model_dump() for r in gw.list_routes()]


@router.get("/admin/circuits", tags=["admin"])
async def admin_circuits(
    gw: Annotated[GatewayRouter, Depends(get_gateway_router)],
) -> list[dict[str, object]]:
    return [c.model_dump() for c in gw.circuit_snapshots()]


@router.post("/admin/circuits/{target_name}/reset", tags=["admin"])
async def reset_circuit(
    target_name: str,
    gw: Annotated[GatewayRouter, Depends(get_gateway_router)],
) -> dict[str, str]:
    if not gw.reset_circuit(target_name):
        raise HTTPException(status_code=404, detail=f"Unknown target: {target_name}")
    return {"status": "reset", "target_name": target_name}


@router.get("/admin/usage", tags=["admin"])
async def admin_usage(
    gw: Annotated[GatewayRouter, Depends(get_gateway_router)],
) -> list[dict[str, object]]:
    return [u.model_dump() for u in gw.policy_enforcer.all_snapshots()]
