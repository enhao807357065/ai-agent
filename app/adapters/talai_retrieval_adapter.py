"""TAL 推理服务的检索侧客户端：embedding 与 rerank。

为什么单独一个 adapter，而不是塞进 chat 客户端：

- 路径不同源。embedding 在 ``/openai-compatible/v1/embeddings``，rerank 在
  ``/v1/rerank``，两者不是一套前缀，不能共用一个 base_url。
- 协议不同源。embedding 是 OpenAI 形状，rerank 是 Cohere/Jina 形状，没有
  ``messages`` 语义，也不产生 chat completion。

本 adapter 只做"把请求变成 HTTP、把响应变成领域对象"，不承担任何检索决策
（分块、RRF 融合、候选裁剪都在知识库侧）。
"""

from __future__ import annotations

from urllib.parse import urlsplit

import httpx

from app.core.config import settings
from app.models.retrieval import (
    EmbeddingBatch,
    RerankItem,
    RerankOutcome,
    RetrievalRequestRejected,
    RetrievalUpstreamUnavailable,
)

RETRYABLE_STATUS = {429, 500, 502, 503, 504}


def default_rerank_url() -> str:
    """从 embedding 的 base_url 推导 rerank 端点（同一 host，不同前缀）。"""
    parts = urlsplit(settings.TALAI_BASE_URL)
    return f"{parts.scheme}://{parts.netloc}/v1/rerank"


def _client() -> httpx.AsyncClient:
    """模块级连接池；检索调用频率低，但复用连接可省掉 TLS 握手。"""
    return _SHARED_CLIENT


_SHARED_CLIENT = httpx.AsyncClient(
    timeout=httpx.Timeout(connect=5.0, read=30.0, write=10.0, pool=5.0),
    limits=httpx.Limits(max_connections=32, max_keepalive_connections=16),
    # 内网域名不走系统/环境代理：httpx 默认 trust_env=True，会读取宿主代理配置，
    # 实测经代理访问 ai-service.tal.com 返回 502（proxy 不转发该内网域），直连为 200。
    trust_env=False,
)


def _reject_message(response: httpx.Response) -> tuple[str, str | None]:
    """只提取上游错误码，不把响应体原样抛给调用方（可能含内部信息）。"""
    code: str | None = None
    try:
        payload = response.json()
    except ValueError:
        payload = None
    if isinstance(payload, dict):
        error = payload.get("error")
        if isinstance(error, dict):
            raw_code = error.get("code") or error.get("type")
            code = str(raw_code) if raw_code is not None else None
    return f"upstream rejected request with status {response.status_code}", code


def _raise_for_status(response: httpx.Response) -> None:
    if 200 <= response.status_code < 300:
        return
    message, code = _reject_message(response)
    if response.status_code in RETRYABLE_STATUS:
        raise RetrievalUpstreamUnavailable(message)
    raise RetrievalRequestRejected(message, status_code=response.status_code, code=code)


class TalAIRetrievalClient:
    """一个目标（物理模型）对应的检索客户端。"""

    def __init__(self, api_key: str, model: str, *, embedding_url: str, rerank_url: str, dimension: int | None = None) -> None:
        self._api_key = api_key
        self._model = model
        self._embedding_url = embedding_url
        self._rerank_url = rerank_url
        self._dimension = dimension

    def _headers(self) -> dict[str, str]:
        # 上游凭据是 "appId:appKey" 复合串，直接放 Bearer。
        return {"Authorization": f"Bearer {self._api_key}", "Content-Type": "application/json"}

    @property
    def dimension(self) -> int | None:
        return self._dimension

    async def embed(self, texts: list[str], dimension: int | None = None) -> EmbeddingBatch:
        requested = dimension if dimension is not None else self._dimension
        payload: dict[str, object] = {"model": self._model, "input": texts, "encoding_format": "float"}
        if requested is not None:
            # 上游接受字符串维度，这里显式转字符串，避免兼容层做隐式类型转换。
            payload["dimension"] = str(requested)
        try:
            response = await _client().post(self._embedding_url, headers=self._headers(), json=payload)
        except httpx.TimeoutException as exc:
            raise TimeoutError(f"embedding upstream timeout: {type(exc).__name__}") from exc
        except httpx.TransportError as exc:
            raise ConnectionError(f"embedding upstream unreachable: {type(exc).__name__}") from exc
        _raise_for_status(response)

        body = response.json()
        data = body.get("data") or []
        if len(data) != len(texts):
            raise RetrievalUpstreamUnavailable(
                f"embedding upstream returned {len(data)} vectors for {len(texts)} inputs"
            )
        # 按 index 排序，不依赖上游返回顺序。
        ordered = sorted(data, key=lambda item: item.get("index", 0))
        vectors = [list(map(float, item["embedding"])) for item in ordered]
        dimensions = len(vectors[0]) if vectors else 0
        for vec in vectors:
            if len(vec) != dimensions:
                raise RetrievalUpstreamUnavailable("embedding upstream returned inconsistent dimensions")
        if requested is not None and dimensions != requested:
            raise RetrievalUpstreamUnavailable(
                f"embedding dimension mismatch: requested {requested}, upstream returned {dimensions}"
            )
        usage = body.get("usage") or {}
        return EmbeddingBatch(
            model=str(body.get("model") or self._model),
            dimensions=dimensions,
            vectors=vectors,
            input_tokens=int(usage.get("prompt_tokens") or 0),
        )

    async def rerank(self, query: str, documents: list[str], top_n: int | None = None) -> RerankOutcome:
        payload: dict[str, object] = {"model": self._model, "query": query, "documents": documents}
        if top_n is not None:
            payload["top_n"] = top_n
        try:
            response = await _client().post(self._rerank_url, headers=self._headers(), json=payload)
        except httpx.TimeoutException as exc:
            raise TimeoutError(f"rerank upstream timeout: {type(exc).__name__}") from exc
        except httpx.TransportError as exc:
            raise ConnectionError(f"rerank upstream unreachable: {type(exc).__name__}") from exc
        _raise_for_status(response)

        body = response.json()
        results = [
            RerankItem(index=int(item["index"]), relevance_score=float(item["relevance_score"]))
            for item in body.get("results") or []
        ]
        for item in results:
            if item.index >= len(documents):
                raise RetrievalUpstreamUnavailable("rerank upstream returned an out-of-range document index")
        usage = body.get("usage") or {}
        return RerankOutcome(
            model=str(body.get("model") or self._model),
            results=results,
            total_tokens=int(usage.get("total_tokens") or 0),
        )
