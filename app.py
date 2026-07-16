from __future__ import annotations

import logging
import time
from typing import Any, cast
from uuid import uuid4

from fastapi import FastAPI, Request
from fastapi.openapi.utils import get_openapi

from service.config import load_settings
from service.errors import install_error_handlers
from service.logging_config import configure_logging, log_event
from service.models import ErrorEnvelope, MerchantFeedRequest, MerchantFinding, MerchantSummary, MerchantValidationOptions, Meta, NormalizedProduct, ProductResult
from service.rapidapi import guard_rapidapi
from service.routes import router


logger = logging.getLogger("merchant_feed_compliance.access")


def create_app() -> FastAPI:
    configure_logging()
    settings = load_settings()
    application = FastAPI(
        title="Merchant Feed Compliance API",
        version=settings.api_version,
        description="Technical validation API for Google Merchant Center feed snapshots.",
    )
    application.state.settings = settings
    install_error_handlers(application)

    @application.middleware("http")
    async def request_context(request: Request, call_next):
        started = time.perf_counter()
        request.state.request_id = str(uuid4())
        response = guard_rapidapi(request, settings)
        if response is None:
            response = await call_next(request)
        processing_ms = round((time.perf_counter() - started) * 1000, 3)
        response.headers["X-Request-ID"] = request.state.request_id
        log_event(
            logger,
            {
                "request_id": request.state.request_id,
                "path": request.url.path,
                "method": request.method,
                "status": response.status_code,
                "processing_ms": processing_ms,
                "approx_bytes": getattr(request.state, "approx_bytes", int(request.headers.get("content-length") or 0)),
                "products_total": getattr(request.state, "products_total", 0),
                "rule_codes": getattr(request.state, "rule_codes", []),
            },
        )
        return response

    application.include_router(router)

    def custom_openapi() -> dict[str, Any]:
        if application.openapi_schema:
            return application.openapi_schema
        schema = get_openapi(
            title=application.title,
            version=application.version,
            description=application.description,
            routes=application.routes,
        )
        schemas = schema.setdefault("components", {}).setdefault("schemas", {})
        for model in (
            MerchantFeedRequest,
            MerchantValidationOptions,
            NormalizedProduct,
            MerchantFinding,
            ProductResult,
            MerchantSummary,
            Meta,
            ErrorEnvelope,
        ):
            schemas.setdefault(model.__name__, model.model_json_schema(ref_template="#/components/schemas/{model}"))
        application.openapi_schema = schema
        return application.openapi_schema

    cast(Any, application).openapi = custom_openapi
    return application


app = create_app()
