"""The sandboxes of two AI companies, answering in the shapes their docs describe (read 2026-12-25). No real answer
was recorded: there's no live key in tests, so what the companies really send isn't proven by these."""

import json
import re
from collections.abc import Awaitable, Callable
from typing import Any

import httpx

ANTHROPIC, OPENAI = "api.anthropic.com", "api.openai.com"


def refusal(status: int, kind: str, message: str, code: str = "") -> httpx.Response:
    return httpx.Response(status, json={"type": "error", "error": {"type": kind, "message": message, "code": code}})


def _uploaded(request: httpx.Request) -> tuple[str, bytes]:
    found = re.search(
        rb'name="file"; filename="([^"]+)"\r\nContent-Type: [^\r]+\r\n\r\n(.*?)\r\n--', request.content, re.S
    )
    assert found is not None
    return found[1].decode(), found[2]


class FakeSandbox:
    """`makes`: the files each turn of work leaves there. `before`: runs before a turn is answered."""

    def __init__(self, *makes: dict[str, bytes], text: str = "The total is 2,550.") -> None:
        self.makes = list(makes) or [{}]
        self.text = text
        self.files: dict[str, tuple[str, bytes]] = {}  # by id
        self.deleted: list[str] = []
        self.asked: list[dict[str, Any]] = []
        self.before: Callable[[int], Awaitable[httpx.Response | None]] | None = None

    def __call__(self, request: httpx.Request) -> Any:
        return self._answer(request)  # httpx waits for it

    async def _answer(self, request: httpx.Request) -> httpx.Response:
        raise NotImplementedError

    def _add(self, name: str, data: bytes) -> str:
        file_id = f"file_{len(self.files) + 1:03}"
        self.files[file_id] = (name, data)
        return file_id

    @property
    def given(self) -> dict[str, bytes]:
        return {name: data for file_id, (name, data) in self.files.items() if file_id in self._given}

    _given: tuple[str, ...] = ()

    async def _turn(self, request: httpx.Request) -> httpx.Response | None:
        self.asked.append(json.loads(request.content))
        return await self.before(len(self.asked)) if self.before else None


class FakeAnthropic(FakeSandbox):
    async def _answer(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/v1/files" and request.method == "POST":
            assert b'name="expires_in_seconds"\r\n\r\n3600' in request.content
            name, data = _uploaded(request)
            self._given = (*self._given, self._add(name, data))
            return httpx.Response(200, json={"id": self._given[-1], "type": "file", "filename": name})
        if path == "/v1/messages":
            return await self._turn(request) or self._message()
        file_id = path.split("/")[3]
        name, data = self.files[file_id]
        if request.method == "DELETE":
            self.deleted.append(name)
            return httpx.Response(200, json={"id": file_id, "type": "file_deleted"})
        if path.endswith("/content"):
            return httpx.Response(200, content=data)
        return httpx.Response(200, json={"id": file_id, "filename": name, "size_bytes": len(data)})

    def _message(self) -> httpx.Response:
        turn = min(len(self.asked), len(self.makes))
        ids = [self._add(name, data) for name, data in self.makes[turn - 1].items()]
        ends = turn == len(self.makes)
        ran = {
            "type": "bash_code_execution_result",
            "stdout": "",
            "stderr": "",
            "return_code": 0,
            "content": [{"type": "bash_code_execution_output", "file_id": file_id} for file_id in ids],
        }
        return httpx.Response(
            200,
            json={
                "id": f"msg_{turn}",
                "type": "message",
                "role": "assistant",
                "container": {"id": "container_1", "expires_at": "2026-12-25T13:00:00Z"},
                "stop_reason": "end_turn" if ends else "pause_turn",
                "content": [
                    {"type": "server_tool_use", "id": "srvtoolu_1", "name": "bash_code_execution", "input": {}},
                    {"type": "bash_code_execution_tool_result", "tool_use_id": "srvtoolu_1", "content": ran},
                    *([{"type": "text", "text": self.text}] if ends else []),
                ],
                "usage": {"input_tokens": 1_000, "cache_read_input_tokens": 1_000, "output_tokens": 500},
            },
        )


class FakeOpenAI(FakeSandbox):
    def __init__(self, *makes: dict[str, bytes], text: str = "The total is 2,550.") -> None:
        super().__init__(*makes, text=text)
        self.containers = 0

    async def _answer(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/v1/containers":
            self.containers += 1
            assert json.loads(request.content)["memory_limit"] == "1g"
            return httpx.Response(200, json={"id": f"cntr_{self.containers}", "object": "container"})
        if path == "/v1/responses":
            if (answer := await self._turn(request)) is not None:
                return answer
            for name, data in self.makes[0].items():
                self._add(name, data)
            said = {"type": "output_text", "text": self.text, "annotations": []}
            return httpx.Response(
                200,
                json={
                    "status": "completed",
                    "output": [
                        {"type": "code_interpreter_call", "container_id": "cntr_1", "status": "completed"},
                        {"type": "message", "content": [said]},
                    ],
                    "usage": {"input_tokens": 2_000, "output_tokens": 500},
                },
            )
        assert path.startswith("/v1/containers/cntr_")
        if request.method == "DELETE":
            self.deleted.append(path.split("/")[3])
            return httpx.Response(200, json={"deleted": True})
        if request.method == "POST":
            name, data = _uploaded(request)
            self._given = (*self._given, self._add(name, data))
            return httpx.Response(200, json={"id": self._given[-1], "path": f"/mnt/data/{name}", "source": "user"})
        if path.endswith("/content"):
            return httpx.Response(200, content=self.files[path.split("/")[5]][1])
        listed = [
            {
                "id": file_id,
                "path": f"/mnt/data/{name}",
                "bytes": len(data),
                "source": "user" if file_id in self._given else "assistant",
            }
            for file_id, (name, data) in self.files.items()
        ]
        return httpx.Response(200, json={"object": "list", "data": listed, "has_more": False})
