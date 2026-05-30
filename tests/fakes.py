from dataclasses import dataclass, field
from typing import Any


@dataclass
class FakeLLMResponse:
    content: str


@dataclass
class FakeLLM:
    content: str
    requests: list[Any] = field(default_factory=list)

    def invoke(self, messages: list[Any]) -> FakeLLMResponse:
        self.requests.append(messages)
        return FakeLLMResponse(self.content)


class FakeWebResponse:
    def __init__(self, body: str, *, status: int = 200, content_type: str = "application/json"):
        self._body = body.encode("utf-8")
        self.status = status
        self.headers = {"content-type": content_type}

    def read(self, max_bytes: int = -1) -> bytes:
        if max_bytes is None or max_bytes < 0:
            return self._body
        return self._body[:max_bytes]

    def __enter__(self) -> "FakeWebResponse":
        return self

    def __exit__(self, exc_type: object, exc: object, tb: object) -> None:
        return None


def fake_urlopen_factory(response: FakeWebResponse):
    calls = []

    def fake_urlopen(request: Any, *, timeout: int):
        calls.append({"url": request.full_url, "headers": dict(request.header_items()), "timeout": timeout})
        return response

    fake_urlopen.calls = calls
    return fake_urlopen
