"""统一 LLM Gateway HTTP API。

三个历史 URL 仅作为相同 Gateway 契约的路径别名：它们使用同一组 Pydantic
入参、出参与 SSE 事件，彻底屏蔽 TAL / DeepSeek 等底层厂商协议差异。
"""

from __future__ import annotations

import time
import uuid
from collections.abc import AsyncIterator

import structlog
import asyncio
import json
from typing import Any, Literal

from fastapi import APIRouter
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel

from app.core.system_prompts import get_version, render_prompt
from app.models.gateway import (
    GatewayCompletedEvent,
    GatewayError,
    GatewayErrorResponse,
    GatewayModelCall,
    GatewayModelInfo,
    GatewayModelsResponse,
    GatewayRequest,
    GatewayResponse,
    GatewayResponseCompletedEvent,
    GatewayResponseErrorEvent,
    GatewayResponseTextDelta,
    GatewayResponseToolCallEvent,
    GatewayTextDelta,
    GatewayToolCallEvent,
    OpenAIChatCompletionChoice,
    OpenAIChatCompletionChunk,
    OpenAIChatCompletionChunkChoice,
    OpenAIChatCompletionDelta,
    OpenAIChatCompletionFunctionCall,
    OpenAIChatCompletionMessage,
    OpenAIChatMessage,
    OpenAIChatCompletionRequest,
    OpenAIChatCompletionResponse,
    OpenAIChatCompletionToolCall,
    OpenAIChatCompletionUsage,
)
from app.models.retrieval import RetrievalRequestRejected, RetrievalUpstreamUnavailable
from app.services.gateway_candidate_selector import GatewayCapabilityUnavailable
from app.services.gateway_structured_output_validator import (
    GatewayStructuredOutputInvalid,
    GatewayStructuredOutputSchemaError,
    json_schema_from_call,
)
from app.services.rate_limiter import RateLimitExceeded
from app.services.gateway_model_router import (
    GatewayConfigurationError,
    GatewayRoutingError,
    GatewayUpstreamUnavailable,
    gateway_model_router,
)

logger = structlog.get_logger(__name__)
router = APIRouter(tags=["LLM Gateway"])


class GatewayPromptReferenceError(ValueError):
    """Prompt 引用不存在、变量不受支持或出现 system message 冲突。"""


def _id(prefix: str = "gwresp") -> str:
    return f"{prefix}_{uuid.uuid4().hex}"


def _now() -> int:
    return int(time.time())


def _sse(event: BaseModel) -> str:
    """统一 Gateway SSE：event type 位于 JSON 的 ``type`` 字段。"""
    return f"data: {event.model_dump_json()}\n\n"


def _gateway_error(
    exc: Exception,
    *,
    stream_started: bool = False,
) -> tuple[int, GatewayError]:
    """将领域/SDK 异常转换为稳定的公开错误码，绝不返回原始 provider 信息。"""
    if isinstance(exc, GatewayPromptReferenceError):
        return 422, GatewayError(code="invalid_prompt_reference", message=str(exc))
    if isinstance(exc, RateLimitExceeded):
        return 429, GatewayError(
            code="rate_limited",
            message="Gateway rate limit exceeded; retry later.",
            retryable=True,
        )
    if isinstance(exc, GatewayRoutingError):
        return 400, GatewayError(code="invalid_model", message=str(exc))
    if isinstance(exc, GatewayCapabilityUnavailable):
        return (503 if exc.retryable else 422), GatewayError(
            code="upstream_unavailable" if exc.retryable else "capability_unavailable",
            message=(
                "All capability-compatible upstream targets are temporarily unavailable."
                if exc.retryable
                else "No target satisfies the requested capabilities."
            ),
            retryable=exc.retryable,
        )
    if isinstance(exc, GatewayStructuredOutputSchemaError):
        return 422, GatewayError(
            code="structured_output_schema_invalid",
            message="The requested JSON Schema is invalid.",
        )
    if isinstance(exc, GatewayStructuredOutputInvalid):
        return 502, GatewayError(
            code="structured_output_invalid",
            message="Upstream output did not satisfy the requested JSON Schema.",
        )
    if isinstance(exc, GatewayConfigurationError):
        return 500, GatewayError(
            code="gateway_configuration_error",
            message="Gateway provider configuration is invalid.",
        )
    # 检索 adapter 的异常若在 Router 之外泄漏（直接调用 adapter 等），同样按上游不可用处理。
    if isinstance(exc, (GatewayUpstreamUnavailable, RetrievalUpstreamUnavailable)):
        return 503, GatewayError(
            code="upstream_unavailable",
            message="All upstream targets are temporarily unavailable.",
            retryable=True,
        )
    if isinstance(exc, RetrievalRequestRejected):
        # 4xx 来自上游对 Gateway 凭据/参数的拒绝，不是调用方的错。
        # 统一报 502，避免把 "appId 无权限" 误报成调用方的 invalid_request。
        return 502, GatewayError(
            code="upstream_request_error",
            message="Upstream rejected the retrieval request.",
        )
    if isinstance(exc, (ConnectionError, TimeoutError, asyncio.TimeoutError)):
        return 502, GatewayError(
            code="upstream_stream_interrupted" if stream_started else "upstream_unavailable",
            message=(
                "Upstream stream was interrupted after output began."
                if stream_started
                else "Upstream service is temporarily unavailable."
            ),
            retryable=not stream_started,
        )

    # 适配不同 SDK：OpenAI / Anthropic 的 HTTP 异常都公开 status_code。
    status_code = getattr(exc, "status_code", None)
    if status_code in {400, 401, 403, 422}:
        return int(status_code), GatewayError(
            code="upstream_request_error",
            message="Upstream rejected the request.",
        )

    logger.exception("gateway.unhandled_error", error_type=type(exc).__name__)
    return 500, GatewayError(code="internal_error", message="Gateway internal error.")


def _error_response(exc: Exception) -> JSONResponse:
    status_code, error = _gateway_error(exc)
    return JSONResponse(
        status_code=status_code,
        content=GatewayErrorResponse(error=error).model_dump(),
    )


def _prompt_id(request: GatewayRequest) -> str | None:
    """仅记录稳定 Prompt ID；绝不记录渲染内容或变量，避免泄露业务/用户数据。"""
    return request.prompt.id if request.prompt is not None else None


def _resolved_messages(request: GatewayRequest) -> list[dict[str, Any]]:
    """将可选的 PromptReference 展开为唯一的 canonical system message。"""
    messages = [message.model_dump(exclude_none=True) for message in request.messages]
    if request.prompt is None:
        return messages

    if any(message["role"] == "system" for message in messages):
        raise GatewayPromptReferenceError(
            "prompt cannot be combined with caller-provided system messages"
        )

    version = get_version(request.prompt.id)
    if version is None:
        raise GatewayPromptReferenceError(f"Unknown prompt version: {request.prompt.id}")

    server_variables = {"current_time"}
    allowed_caller_variables = set(version.variables) - server_variables
    unexpected_variables = set(request.prompt.variables) - allowed_caller_variables
    if unexpected_variables:
        names = ", ".join(sorted(unexpected_variables))
        raise GatewayPromptReferenceError(
            f"Unsupported variables for prompt '{version.id}': {names}"
        )

    variables = {name: "" for name in allowed_caller_variables}
    variables.update(request.prompt.variables)
    return [{"role": "system", "content": render_prompt(version.id, **variables)}, *messages]


def _to_model_call(request: GatewayRequest) -> GatewayModelCall:
    """Gateway 自有 HTTP 请求 → Router 的内部调用 Command。"""
    return GatewayModelCall(
        messages=_resolved_messages(request),
        tools=[
            {
                "type": "function",
                "function": tool.model_dump(),
            }
            for tool in request.tools
        ] if request.tools else None,
        temperature=request.temperature,
        max_tokens=request.max_tokens,
        response_format=request.response_format,
    )


def _normalize_openai_message(message: OpenAIChatMessage) -> dict[str, Any]:
    """将 OpenAI text content parts 收敛为现有内部 string content。"""
    normalized = message.model_dump(exclude_none=True)
    content = normalized.get("content")
    if isinstance(content, list):
        normalized["content"] = "\n".join(part["text"] for part in content)
    return normalized


def _openai_to_model_call(request: OpenAIChatCompletionRequest) -> GatewayModelCall:
    """OpenAI Chat Completions 请求 → Gateway canonical call。"""
    max_tokens = request.max_completion_tokens or request.max_tokens or 4096
    return GatewayModelCall(
        messages=[_normalize_openai_message(message) for message in request.messages],
        tools=[tool.model_dump() for tool in request.tools] if request.tools else None,
        tool_choice=request.tool_choice,
        temperature=request.temperature,
        max_tokens=max_tokens,
        response_format=request.response_format,
    )


def _openai_usage(usage) -> OpenAIChatCompletionUsage:
    return OpenAIChatCompletionUsage(
        prompt_tokens=usage.input_tokens,
        completion_tokens=usage.output_tokens,
        total_tokens=usage.total_tokens,
    )


def _openai_tool_calls(tool_calls) -> list[OpenAIChatCompletionToolCall] | None:
    if not tool_calls:
        return None
    return [
        OpenAIChatCompletionToolCall(
            id=tool.id,
            function=OpenAIChatCompletionFunctionCall(
                name=tool.name,
                arguments=json.dumps(tool.arguments, ensure_ascii=False),
            ),
        )
        for tool in tool_calls
    ]


@router.get("/v1/models", response_model=GatewayModelsResponse)
async def list_models() -> GatewayModelsResponse:
    """列出网关对外暴露的逻辑模型名。"""
    return GatewayModelsResponse(
        data=[GatewayModelInfo(id=model) for model in gateway_model_router.logical_models]
    )


async def _gateway_response(
    request: GatewayRequest,
    *,
    request_id: str,
    request_started: float,
) -> GatewayResponse | JSONResponse:
    """三个 URL 共用的非流式执行入口，统一转换所有运行期异常。"""
    try:
        result = await gateway_model_router.complete(request.model, _to_model_call(request))
    except Exception as exc:
        _, error = _gateway_error(exc)
        logger.warning(
            "gateway.http_request_failed",
            request_id=request_id,
            logical_model=request.model,
            prompt_id=_prompt_id(request),
            stream=False,
            code=error.code,
            error_type=type(exc).__name__,
            total_latency_ms=round((time.perf_counter() - request_started) * 1000),
        )
        return _error_response(exc)

    logger.info(
        "gateway.http_request_completed",
        request_id=request_id,
        logical_model=request.model,
        prompt_id=_prompt_id(request),
        stream=False,
        target_id=result.route.target_id,
        provider=result.route.provider,
        upstream_model=result.route.upstream_model,
        candidate_index=result.route.attempt,
        input_tokens=result.usage.input_tokens,
        output_tokens=result.usage.output_tokens,
        total_tokens=result.usage.total_tokens,
        total_latency_ms=round((time.perf_counter() - request_started) * 1000),
    )
    return GatewayResponse(
        id=request_id,
        created=_now(),
        model=request.model,
        content=result.content,
        tool_calls=result.tool_calls,
        finish_reason=result.finish_reason,
        usage=result.usage,
    )


async def _stream_gateway_response(
    request: GatewayRequest,
    *,
    request_id: str,
    request_started: float,
) -> AsyncIterator[str]:
    """三个 URL 共用的流式入口；运行期失败以 ``gateway.error`` SSE 表达。"""
    emitted_output = False
    ttft_ms: int | None = None
    try:
        async for event in gateway_model_router.stream(request.model, _to_model_call(request)):
            if isinstance(event, GatewayTextDelta):
                if not emitted_output:
                    ttft_ms = round((time.perf_counter() - request_started) * 1000)
                emitted_output = True
                yield _sse(GatewayResponseTextDelta(
                    id=request_id,
                    model=request.model,
                    content=event.content,
                ))
            elif isinstance(event, GatewayToolCallEvent):
                if not emitted_output:
                    ttft_ms = round((time.perf_counter() - request_started) * 1000)
                emitted_output = True
                yield _sse(GatewayResponseToolCallEvent(
                    id=request_id,
                    model=request.model,
                    tool_call=event.tool_call,
                ))
            elif isinstance(event, GatewayCompletedEvent):
                logger.info(
                    "gateway.http_request_completed",
                    request_id=request_id,
                    logical_model=request.model,
                    prompt_id=_prompt_id(request),
                    stream=True,
                    target_id=event.route.target_id,
                    provider=event.route.provider,
                    upstream_model=event.route.upstream_model,
                    candidate_index=event.route.attempt,
                    input_tokens=event.usage.input_tokens,
                    output_tokens=event.usage.output_tokens,
                    total_tokens=event.usage.total_tokens,
                    total_latency_ms=round((time.perf_counter() - request_started) * 1000),
                    ttft_ms=ttft_ms,
                )
                yield _sse(GatewayResponseCompletedEvent(
                    id=request_id,
                    model=request.model,
                    finish_reason=event.finish_reason,
                    usage=event.usage,
                ))
    except Exception as exc:
        _, error = _gateway_error(exc, stream_started=emitted_output)
        logger.warning(
            "gateway.http_request_failed",
            request_id=request_id,
            logical_model=request.model,
            prompt_id=_prompt_id(request),
            stream=True,
            code=error.code,
            error_type=type(exc).__name__,
            emitted_output=emitted_output,
            total_latency_ms=round((time.perf_counter() - request_started) * 1000),
            ttft_ms=ttft_ms,
        )
        yield _sse(GatewayResponseErrorEvent(
            id=request_id,
            model=request.model,
            error=error,
        ))


async def _handle_gateway(request: GatewayRequest) -> GatewayResponse | JSONResponse | StreamingResponse:
    request_id = _id()
    request_started = time.perf_counter()
    logger.info(
        "gateway.request",
        request_id=request_id,
        logical_model=request.model,
        prompt_id=_prompt_id(request),
        stream=request.stream,
    )

    # StreamingResponse 开始发送后无法改写为 HTTP 4xx，因此预校验必须在这里完成。
    try:
        gateway_model_router.resolve(request.model)
        json_schema_from_call(_to_model_call(request))
    except Exception as exc:
        _, error = _gateway_error(exc)
        logger.warning(
            "gateway.http_request_failed",
            request_id=request_id,
            logical_model=request.model,
            prompt_id=_prompt_id(request),
            stream=request.stream,
            code=error.code,
            error_type=type(exc).__name__,
            total_latency_ms=round((time.perf_counter() - request_started) * 1000),
        )
        return _error_response(exc)

    if request.stream:
        return StreamingResponse(
            _stream_gateway_response(
                request,
                request_id=request_id,
                request_started=request_started,
            ),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )
    return await _gateway_response(
        request,
        request_id=request_id,
        request_started=request_started,
    )


async def _openai_chat_response(
    request: OpenAIChatCompletionRequest,
    *,
    request_id: str,
    request_started: float,
) -> OpenAIChatCompletionResponse | JSONResponse:
    """OpenAI Chat Completions 非流式编码。"""
    try:
        result = await gateway_model_router.complete(request.model, _openai_to_model_call(request))
    except Exception as exc:
        return _error_response(exc)

    return OpenAIChatCompletionResponse(
        id=request_id,
        created=_now(),
        model=request.model,
        choices=[OpenAIChatCompletionChoice(
            message=OpenAIChatCompletionMessage(
                content=result.content or None,
                tool_calls=_openai_tool_calls(result.tool_calls),
            ),
            finish_reason=result.finish_reason,
        )],
        usage=_openai_usage(result.usage),
    )


async def _stream_openai_chat_response(
    request: OpenAIChatCompletionRequest,
    *,
    request_id: str,
    request_started: float,
) -> AsyncIterator[str]:
    """OpenAI Chat Completions SSE：chunk + [DONE]。"""
    sent_role = False
    tool_index = 0
    try:
        async for event in gateway_model_router.stream(request.model, _openai_to_model_call(request)):
            if isinstance(event, GatewayTextDelta):
                delta = OpenAIChatCompletionDelta(
                    role="assistant" if not sent_role else None,
                    content=event.content,
                )
                sent_role = True
                yield _sse(OpenAIChatCompletionChunk(
                    id=request_id, created=_now(), model=request.model,
                    choices=[OpenAIChatCompletionChunkChoice(delta=delta)],
                ))
            elif isinstance(event, GatewayToolCallEvent):
                delta = OpenAIChatCompletionDelta(
                    role="assistant" if not sent_role else None,
                    tool_calls=[{
                        "index": tool_index,
                        "id": event.tool_call.id,
                        "type": "function",
                        "function": {
                            "name": event.tool_call.name,
                            "arguments": json.dumps(event.tool_call.arguments, ensure_ascii=False),
                        },
                    }],
                )
                sent_role = True
                tool_index += 1
                yield _sse(OpenAIChatCompletionChunk(
                    id=request_id, created=_now(), model=request.model,
                    choices=[OpenAIChatCompletionChunkChoice(delta=delta)],
                ))
            elif isinstance(event, GatewayCompletedEvent):
                yield _sse(OpenAIChatCompletionChunk(
                    id=request_id, created=_now(), model=request.model,
                    choices=[OpenAIChatCompletionChunkChoice(
                        delta=OpenAIChatCompletionDelta(),
                        finish_reason=event.finish_reason,
                    )],
                ))
                yield "data: [DONE]\n\n"
    except Exception as exc:
        _, error = _gateway_error(exc, stream_started=sent_role)
        yield _sse(OpenAIChatCompletionChunk(
            id=request_id, created=_now(), model=request.model,
            choices=[OpenAIChatCompletionChunkChoice(
                delta=OpenAIChatCompletionDelta(content=f"[gateway error: {error.code}]"),
                finish_reason="stop",
            )],
        ))
        yield "data: [DONE]\n\n"


async def _handle_openai_chat(request: OpenAIChatCompletionRequest) -> OpenAIChatCompletionResponse | JSONResponse | StreamingResponse:
    request_id = _id("chatcmpl")
    request_started = time.perf_counter()
    try:
        gateway_model_router.resolve(request.model)
        json_schema_from_call(_openai_to_model_call(request))
    except Exception as exc:
        return _error_response(exc)

    if request.stream:
        return StreamingResponse(
            _stream_openai_chat_response(request, request_id=request_id, request_started=request_started),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )
    return await _openai_chat_response(request, request_id=request_id, request_started=request_started)


@router.post("/v1/chat/completions", response_model=OpenAIChatCompletionResponse)
async def chat_completions(request: OpenAIChatCompletionRequest) -> OpenAIChatCompletionResponse | JSONResponse | StreamingResponse:
    """OpenAI Chat Completions 兼容入口，供 OpenAI SDK / Agent Loop 直接调用。"""
    return await _handle_openai_chat(request)


@router.post("/v1/responses", response_model=GatewayResponse)
async def responses(request: GatewayRequest) -> GatewayResponse | JSONResponse | StreamingResponse:
    return await _handle_gateway(request)


@router.post("/v1/messages", response_model=GatewayResponse)
async def anthropic_messages(request: GatewayRequest) -> GatewayResponse | JSONResponse | StreamingResponse:
    return await _handle_gateway(request)
