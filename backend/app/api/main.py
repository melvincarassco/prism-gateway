from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import uvicorn
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from backend.app.api.routes import router as api_router
from backend.app.core.config import Settings, get_settings, load_routing_table
from backend.app.core.logging import configure_logging
from backend.app.providers.base import LLMProvider
from backend.app.providers.ollama import OllamaProvider
from backend.app.providers.openai_compat import OpenAICompatProvider
from backend.app.routing.router import GatewayRouter


def build_default_router(settings: Settings) -> GatewayRouter:
    routing_table = load_routing_table(settings.routes_file)
    providers: dict[str, LLMProvider] = {
        "ollama": OllamaProvider(),
        "openai": OpenAICompatProvider(api_key=settings.openai_api_key),
    }
    return GatewayRouter(
        routing_table=routing_table,
        providers=providers,
        settings=settings,
    )


def create_app(
    gateway_router: GatewayRouter | None = None,
    settings: Settings | None = None,
) -> FastAPI:
    cfg = settings or get_settings()
    configure_logging(log_level=cfg.log_level, json_logs=cfg.env == "prod")

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        if not hasattr(app.state, "gateway_router"):
            app.state.gateway_router = gateway_router or build_default_router(cfg)
        yield

    app = FastAPI(
        title="PrismGateway",
        version="0.1.0",
        description="OpenAI-compatible LLM Gateway with fallback routing and circuit breakers.",
        lifespan=lifespan,
    )
    if gateway_router is not None:
        app.state.gateway_router = gateway_router

    app.add_middleware(
        CORSMiddleware,
        allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.include_router(api_router)
    return app


app = create_app()


def run() -> None:
    uvicorn.run("backend.app.api.main:app", host="0.0.0.0", port=8080, reload=False)
