"""Gateway 检索侧协议模型。

对外只暴露两个契约：

- ``POST /v1/embeddings``：OpenAI Embeddings 兼容（``text-embedding-v4`` 的
  ``dimension`` 上游接受字符串，本层统一收成 int 后回写数字）。
- ``POST /v1/rerank``：Cohere/Jina 风格（``query + documents + top_n`` 进，
  ``results[index, relevance_score]`` 出）。上游没有 OpenAI 对应物，因此不做协议同化。

模型名一律是逻辑名（``embedding-default`` / ``rerank-default``），物理模型名只在
``TargetProfile`` 里出现，检索侧永远不该感知 ``text-embedding-v4``。
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator

# 单次批量上限。上游真实限额尚未确认，先在 Gateway 侧收一个保守值：
# 超限时给调用方明确的 422，而不是让上游返回含糊的 400。
MAX_EMBEDDING_INPUTS = 64
MAX_RERANK_DOCUMENTS = 100


class OpenAIEmbeddingRequest(BaseModel):
    model: str = Field(min_length=1)
    input: str | list[str]
    # 上游接受字符串 "1024"；同时兼容数字，本层归一为 int。
    dimension: int | str | None = None
    encoding_format: Literal["float"] = "float"
    user: str | None = None

    @field_validator("input")
    @classmethod
    def _non_empty(cls, value: str | list[str]) -> str | list[str]:
        items = [value] if isinstance(value, str) else value
        if not items:
            raise ValueError("input must contain at least one text")
        if len(items) > MAX_EMBEDDING_INPUTS:
            raise ValueError(f"input supports at most {MAX_EMBEDDING_INPUTS} texts per request")
        for item in items:
            if not isinstance(item, str) or not item.strip():
                raise ValueError("every input element must be a non-empty string")
        return value

    @field_validator("dimension")
    @classmethod
    def _dimension_range(cls, value: int | str | None) -> int | str | None:
        if value is None:
            return None
        try:
            parsed = int(value)
        except (TypeError, ValueError) as exc:
            raise ValueError("dimension must be an integer") from exc
        if not 1 <= parsed <= 8192:
            raise ValueError("dimension must be between 1 and 8192")
        return value

    @property
    def texts(self) -> list[str]:
        return [self.input] if isinstance(self.input, str) else list(self.input)

    @property
    def resolved_dimension(self) -> int | None:
        return None if self.dimension is None else int(self.dimension)


class EmbeddingDatum(BaseModel):
    object: Literal["embedding"] = "embedding"
    index: int
    embedding: list[float]


class EmbeddingUsage(BaseModel):
    prompt_tokens: int = Field(default=0, ge=0)
    total_tokens: int = Field(default=0, ge=0)


class OpenAIEmbeddingResponse(BaseModel):
    object: Literal["list"] = "list"
    data: list[EmbeddingDatum]
    model: str
    usage: EmbeddingUsage


class RerankRequest(BaseModel):
    model: str = Field(min_length=1)
    query: str = Field(min_length=1)
    documents: list[str] = Field(min_length=1, max_length=MAX_RERANK_DOCUMENTS)
    top_n: int | None = Field(default=None, gt=0)

    @field_validator("query")
    @classmethod
    def _query_not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("query must not be blank")
        return value

    @field_validator("documents")
    @classmethod
    def _documents_not_blank(cls, value: list[str]) -> list[str]:
        for item in value:
            if not isinstance(item, str) or not item.strip():
                raise ValueError("every document must be a non-empty string")
        return value

    @model_validator(mode="after")
    def _top_n_within_documents(self) -> RerankRequest:
        if self.top_n is not None and self.top_n > len(self.documents):
            raise ValueError("top_n must not exceed the number of documents")
        return self

    @property
    def resolved_top_n(self) -> int:
        return self.top_n or len(self.documents)


class RerankItem(BaseModel):
    index: int = Field(ge=0)
    relevance_score: float


class RerankUsage(BaseModel):
    total_tokens: int = Field(default=0, ge=0)


class RerankResponse(BaseModel):
    model: str
    results: list[RerankItem]
    usage: RerankUsage


class EmbeddingBatch(BaseModel):
    """Router 交给 API 层的内部结果；``dimensions`` 是上游回写的真实维度。"""

    model: str
    dimensions: int
    vectors: list[list[float]]
    input_tokens: int = 0


class RerankOutcome(BaseModel):
    model: str
    results: list[RerankItem]
    total_tokens: int = 0


class RetrievalUpstreamUnavailable(RuntimeError):
    """上游 5xx/429/网络故障：可重试、可 fallback。"""


class RetrievalRequestRejected(Exception):
    """上游明确拒绝（4xx）：不重试、不 fallback，原样交给 API 层归一化。"""

    def __init__(self, message: str, status_code: int, code: str | None = None) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
