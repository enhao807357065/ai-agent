"""检索侧端点契约测试：``/v1/embeddings`` 与 ``/v1/rerank``。

覆盖三层关注点：
1. 协议形状：OpenAI Embeddings 兼容 / Cohere 风格 rerank 的请求与响应字段。
2. 尺寸约束：批量上限、维度是索引契约（不匹配必须拒绝）。
3. 错误归一：所有失败都是 ``{"object":"gateway.error"}`` 信封，且不泄露上游信息。
"""

from __future__ import annotations

from fastapi.testclient import TestClient

from app.main import create_app
from app.models.capabilities import ModelCapability
from app.models.retrieval import (
    MAX_EMBEDDING_INPUTS,
    EmbeddingBatch,
    RerankItem,
    RerankOutcome,
    RetrievalRequestRejected,
    RetrievalUpstreamUnavailable,
)
from app.services.gateway_model_router import GatewayUpstreamUnavailable


class FakeRetrievalRouter:
    """替代 GatewayModelRouter：只记录参数并返回固定形状，不触碰网络。"""

    def __init__(self) -> None:
        self.embed_calls: list[tuple[str | None, list[str], int | None]] = []
        self.rerank_calls: list[tuple[str | None, str, list[str], int | None]] = []
        self.embed_error: Exception | None = None
        self.rerank_error: Exception | None = None

    async def embed(
        self,
        logical_model: str | None,
        texts: list[str],
        dimension: int | None = None,
    ) -> EmbeddingBatch:
        self.embed_calls.append((logical_model, list(texts), dimension))
        if self.embed_error is not None:
            raise self.embed_error
        return EmbeddingBatch(
            model="text-embedding-v4",
            dimensions=dimension or 1024,
            vectors=[[0.01 * index, 0.02 * index, 0.03 * index] for index in range(len(texts))],
            input_tokens=7 * len(texts),
        )

    async def rerank(
        self,
        logical_model: str | None,
        query: str,
        documents: list[str],
        top_n: int | None = None,
    ) -> RerankOutcome:
        self.rerank_calls.append((logical_model, query, list(documents), top_n))
        if self.rerank_error is not None:
            raise self.rerank_error
        count = top_n or len(documents)
        return RerankOutcome(
            model="qwen3-rerank",
            results=[RerankItem(index=index, relevance_score=1.0 - 0.1 * index) for index in range(count)],
            total_tokens=99,
        )


def client_with_fake_router(monkeypatch, fake: FakeRetrievalRouter | None = None) -> TestClient:
    import app.api.gateway as gateway

    monkeypatch.setattr(gateway, "gateway_model_router", fake or FakeRetrievalRouter())
    return TestClient(create_app())


def test_embeddings_returns_openai_shape_and_preserves_order(monkeypatch):
    fake = FakeRetrievalRouter()
    with client_with_fake_router(monkeypatch, fake) as client:
        response = client.post(
            "/v1/embeddings",
            json={"model": "embedding-default", "input": ["第一段", "第二段"], "dimension": "1024"},
        )

    assert response.status_code == 200
    body = response.json()
    assert body["object"] == "list"
    assert body["model"] == "text-embedding-v4"
    assert [item["index"] for item in body["data"]] == [0, 1]
    assert all(item["object"] == "embedding" for item in body["data"])
    assert [len(item["embedding"]) for item in body["data"]] == [3, 3]
    assert body["usage"] == {"prompt_tokens": 14, "total_tokens": 14}
    # 字符串维度在入口归一为 int 后传给 Router
    assert fake.embed_calls == [("embedding-default", ["第一段", "第二段"], 1024)]


def test_embeddings_accepts_single_string_input(monkeypatch):
    fake = FakeRetrievalRouter()
    with client_with_fake_router(monkeypatch, fake) as client:
        response = client.post("/v1/embeddings", json={"model": "embedding-default", "input": "单段"})

    assert response.status_code == 200
    assert len(response.json()["data"]) == 1
    assert fake.embed_calls[0][1] == ["单段"]
    assert fake.embed_calls[0][2] is None


def test_embeddings_rejects_batch_over_limit_without_calling_upstream(monkeypatch):
    fake = FakeRetrievalRouter()
    with client_with_fake_router(monkeypatch, fake) as client:
        response = client.post(
            "/v1/embeddings",
            json={"model": "embedding-default", "input": ["x"] * (MAX_EMBEDDING_INPUTS + 1)},
        )

    assert response.status_code == 422
    assert response.json()["object"] == "gateway.error"
    assert response.json()["error"]["code"] == "invalid_request"
    assert fake.embed_calls == []


def test_embeddings_rejects_unsupported_dimension_against_declared_target(monkeypatch):
    # 这里故意用真实 Router：维度不一致必须由 target 声明拦下，而不是打上游。
    with TestClient(create_app()) as client:
        response = client.post(
            "/v1/embeddings",
            json={"model": "embedding-default", "input": "x", "dimension": 768},
        )

    assert response.status_code == 400
    error = response.json()["error"]
    assert error["code"] == "invalid_model"
    assert error["retryable"] is False
    assert "dimension" in error["message"].lower()


def test_embeddings_rejects_unknown_logical_model(monkeypatch):
    with TestClient(create_app()) as client:
        response = client.post("/v1/embeddings", json={"model": "embedding-nope", "input": "x"})

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "invalid_model"


def test_embeddings_maps_upstream_failure_to_503(monkeypatch):
    fake = FakeRetrievalRouter()
    fake.embed_error = GatewayUpstreamUnavailable("all targets failed")
    with client_with_fake_router(monkeypatch, fake) as client:
        response = client.post("/v1/embeddings", json={"model": "embedding-default", "input": "x"})

    assert response.status_code == 503
    error = response.json()["error"]
    assert error["code"] == "upstream_unavailable"
    assert error["retryable"] is True


def test_embeddings_maps_upstream_rejection_to_502(monkeypatch):
    """上游 4xx 是 Gateway 凭据/参数问题，不能报成调用方的 invalid_request。"""
    fake = FakeRetrievalRouter()
    fake.embed_error = RetrievalRequestRejected("forbidden", status_code=403)
    with client_with_fake_router(monkeypatch, fake) as client:
        response = client.post("/v1/embeddings", json={"model": "embedding-default", "input": "x"})

    assert response.status_code == 502
    error = response.json()["error"]
    assert error["code"] == "upstream_request_error"
    assert "forbidden" not in error["message"]


def test_rerank_returns_indices_and_scores(monkeypatch):
    fake = FakeRetrievalRouter()
    documents = ["文本排序模型用于搜索", "量子计算", "预训练语言模型带来新进展"]
    with client_with_fake_router(monkeypatch, fake) as client:
        response = client.post(
            "/v1/rerank",
            json={"model": "rerank-default", "query": "什么是文本排序模型", "documents": documents, "top_n": 2},
        )

    assert response.status_code == 200
    body = response.json()
    assert body["model"] == "qwen3-rerank"
    assert [item["index"] for item in body["results"]] == [0, 1]
    assert body["results"][0]["relevance_score"] > body["results"][1]["relevance_score"]
    assert body["usage"] == {"total_tokens": 99}
    assert fake.rerank_calls == [
        ("rerank-default", "什么是文本排序模型", documents, 2)
    ]


def test_rerank_defaults_top_n_to_document_count(monkeypatch):
    fake = FakeRetrievalRouter()
    with client_with_fake_router(monkeypatch, fake) as client:
        response = client.post(
            "/v1/rerank",
            json={"model": "rerank-default", "query": "q", "documents": ["a", "b", "c"]},
        )

    assert response.status_code == 200
    assert len(response.json()["results"]) == 3
    assert fake.rerank_calls[0][3] == 3  # resolved_top_n 在入口补齐


def test_rerank_rejects_empty_documents_with_gateway_envelope(monkeypatch):
    fake = FakeRetrievalRouter()
    with client_with_fake_router(monkeypatch, fake) as client:
        response = client.post(
            "/v1/rerank",
            json={"model": "rerank-default", "query": "q", "documents": []},
        )

    assert response.status_code == 422
    # 关键回归：缺了 main.py 的路径白名单，这里会漏出 FastAPI 裸 detail
    assert response.json()["object"] == "gateway.error"
    assert response.json()["error"]["code"] == "invalid_request"
    assert fake.rerank_calls == []


def test_rerank_rejects_top_n_larger_than_documents(monkeypatch):
    fake = FakeRetrievalRouter()
    with client_with_fake_router(monkeypatch, fake) as client:
        response = client.post(
            "/v1/rerank",
            json={"model": "rerank-default", "query": "q", "documents": ["a"], "top_n": 5},
        )

    assert response.status_code == 422
    assert response.json()["object"] == "gateway.error"
    assert fake.rerank_calls == []


def test_rerank_maps_upstream_failure_to_503(monkeypatch):
    fake = FakeRetrievalRouter()
    fake.rerank_error = RetrievalUpstreamUnavailable("boom")
    with client_with_fake_router(monkeypatch, fake) as client:
        response = client.post(
            "/v1/rerank",
            json={"model": "rerank-default", "query": "q", "documents": ["a"]},
        )

    assert response.status_code == 503
    assert response.json()["error"]["retryable"] is True


def test_capability_enum_covers_retrieval():
    """能力枚举是配置解析的前置契约，改名会静默让 target 不可选。"""
    assert ModelCapability.EMBEDDING.value == "embedding"
    assert ModelCapability.RERANK.value == "rerank"
