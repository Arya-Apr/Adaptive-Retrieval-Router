import numpy as np

from adaptive_router.agents.llm import LLM, ChatResult, ToolCall
from adaptive_router.models import SearchResult


class FakeEmbedder:
    """Deterministic bag-of-words embedder: no model download, similar words give similar vectors."""
    model_name = "fake-v1"

    def _vec(self, text):
        v = np.zeros(64)
        for w in text.lower().split():
            v[hash(w) % 64] += 1
        n = np.linalg.norm(v)
        return v / n if n else v

    def embed_documents(self, texts):
        return np.stack([self._vec(t) for t in texts])

    def embed_query(self, q):
        return self._vec(q)


class FakeReranker:
    model_name = "fake-rerank"
    fail = False

    def score(self, query, docs):
        if self.fail:
            raise RuntimeError("boom")
        return [float(sum(w in d.lower() for w in query.lower().split())) for d in docs]


class ScriptedLLM(LLM):
    """Replays a fixed list of ChatResults (repeating the last), recording every request."""
    def __init__(self, *results: ChatResult):
        self.results, self.requests = list(results), []

    async def chat(self, messages, tools=None, schema=None, timeout=30.0, max_tokens=None):
        self.requests.append({"messages": messages, "tools": tools, "schema": schema, "max_tokens": max_tokens})
        return self.results.pop(0) if len(self.results) > 1 else self.results[0]


def call(name, **args):
    return ChatResult(tool_calls=[ToolCall(name, args)], prompt_tokens=10, completion_tokens=5)


def say(text):
    return ChatResult(content=text, prompt_tokens=10, completion_tokens=5)


class FakeLearn:
    def __init__(self, fail=False):
        self.fail, self.fetched = fail, []

    async def search(self, query, sources, user_id):
        from adaptive_router.learn import LearnUnavailable
        if self.fail:
            raise LearnUnavailable
        return [SearchResult(document_id=f"https://learn.microsoft.com/azure/doc{i}", url=f"https://learn.microsoft.com/azure/doc{i}",
                             title=f"Doc {i}", snippet=f"Snippet {i} about storage limits.", source="microsoft-learn", score=1 / i,
                             retrieval_method="mcp") for i in (1, 2, 3)]

    async def fetch(self, url):
        from adaptive_router.learn import LearnUnavailable
        if self.fail:
            raise LearnUnavailable
        self.fetched.append(url)
        return "Full page text. The limit is 5 PiB per account."
