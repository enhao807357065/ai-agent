"""检索侧 HTTP 契约：``/v1/embeddings`` 与 ``/v1/rerank``。

两个端点都只是"协议翻译 + 调用 GatewayModelRouter"：

- 写什么模型名由调用方给（逻辑名），物理模型/凭据/超时/重试/限流/健康全在 Router。
- 这里不做任何检索决策（分块、融合、候选裁剪属于知识库侧）。
"""

from __future__ import annotations

import time

import structlog
from fastapi import APIRouter
from fastapi.responses import JSONResponse

# 以模块方式引用：测试里 monkeypatch app.api.gateway.gateway_model_router 才能生效。
from app.api import gateway as gateway_api
from app.models.retrieval import (
    EmbeddingDatum,
    EmbeddingUsage,
    OpenAIEmbeddingRequest,
    OpenAIEmbeddingResponse,
    RerankRequest,
    RerankResponse,
    RerankUsage,
)

logger = structlog.get_logger(__name__)
router = APIRouter(tags=["Retrieval"])


def _log_failure(kind: str, model: str, exc: Exception, started: float) -> None:
    _, error = gateway_api._gateway_error(exc)
    logger.warning(
        f"gateway.http_{kind}_failed",
        logical_model=model,
        code=error.code,
        error_type=type(exc).__name__,
        total_latency_ms=round((time.perf_counter() - started) * 1000),
    )


@router.post("/v1/embeddings", response_model=OpenAIEmbeddingResponse)
async def create_embeddings(request: OpenAIEmbeddingRequest) -> OpenAIEmbeddingResponse | JSONResponse:
    """OpenAI Embeddings 兼容入口。

    ``dimension`` 允许缺省（上游默认 1024）；一旦显式传入，就必须与 target 声明一致，
    否则 Router 直接拒绝——维度是索引契约的一部分，不能静默漂移。
    """
    started = time.perf_counter()
    try:
        batch = await gateway_api.gateway_model_router.embed(
            request.model,
            request.texts,
            request.resolved_dimension,
        )
    except Exception as exc:
        _log_failure("embedding", request.model, exc, started)
        return gateway_api._error_response(exc)

    logger.info(
        "gateway.http_embedding_completed",
        logical_model=request.model,
        upstream_model=batch.model,
        dimensions=batch.dimensions,
        input_count=len(request.texts),
        input_tokens=batch.input_tokens,
        total_latency_ms=round((time.perf_counter() - started) * 1000),
    )
    return OpenAIEmbeddingResponse(
        data=[EmbeddingDatum(index=index, embedding=vector) for index, vector in enumerate(batch.vectors)],
        model=batch.model,
        usage=EmbeddingUsage(prompt_tokens=batch.input_tokens, total_tokens=batch.input_tokens),
    )


@router.post("/v1/rerank", response_model=RerankResponse)
async def create_rerank(request: RerankRequest) -> RerankResponse | JSONResponse:
    """Cohere/Jina 风格 rerank：返回的 ``index`` 指回请求里的 ``documents`` 下标。"""
    started = time.perf_counter()
    try:
        outcome = await gateway_api.gateway_model_router.rerank(
            request.model,
            request.query,
            request.documents,
            request.resolved_top_n,
        )
    except Exception as exc:
        _log_failure("rerank", request.model, exc, started)
        return gateway_api._error_response(exc)

    logger.info(
        "gateway.http_rerank_completed",
        logical_model=request.model,
        upstream_model=outcome.model,
        document_count=len(request.documents),
        returned_count=len(outcome.results),
        total_tokens=outcome.total_tokens,
        total_latency_ms=round((time.perf_counter() - started) * 1000),
    )
    return RerankResponse(
        model=outcome.model,
        results=outcome.results,
        usage=RerankUsage(total_tokens=outcome.total_tokens),
    )
