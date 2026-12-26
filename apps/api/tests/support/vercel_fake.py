"""Vercel, as far as a server whose worker sleeps knows it (ADR 0061): how many workers it was asked for, and the
alarms it was given. No test asks the real one."""

import json
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

import httpx
from pydantic import SecretStr

TOKEN = "test-vercel-token-not-real-1234"
SHORT_LIVED = "test-oidc-token-not-real-1234"


class FakeVercel:
    def __init__(self) -> None:
        self.asked: list[int] = []  # each number of workers, in order
        self.alarms: list[dict[str, Any]] = []
        self.refuses: set[str] = set()  # "1", "0" or "alarm": answered with 500
        self.before: Callable[[str], Awaitable[None]] | None = None  # runs while a request waits for its answer
        self.rings: Callable[[dict[str, Any]], None] | None = None  # hears each alarm: what the web service does
        self.transport = httpx.MockTransport(self._handle)

    async def _handle(self, request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        if request.url.host == "api.vercel.com":
            assert (request.method, request.url.path) == ("PUT", "/v1/projects/prj_test/daemons/worker/instances")
            assert request.headers["authorization"] == f"Bearer {TOKEN}"
            (count,) = [body["sin1"]]
            what = str(count)
            self.asked.append(count)
        else:
            assert (request.method, str(request.url)) == (
                "POST",
                "https://sin1.vercel-queue.com/api/v3/topic/wake-worker",
            )
            assert request.headers["authorization"] == f"Bearer {SHORT_LIVED}"
            what = "alarm"
        if self.before is not None:
            await self.before(what)
        if what in self.refuses:
            return httpx.Response(500, json={"error": {"message": "Something is wrong here."}})
        if what == "alarm":
            self.alarms.append({**body, **dict(request.headers)})
            if self.rings is not None:
                self.rings(body)
            return httpx.Response(201, json={"messageId": "msg_1"})
        return httpx.Response(200, json={"ok": True})


def it_sleeps(tmp_path: Path) -> dict[str, Any]:
    """The settings of a server on Vercel whose worker sleeps, besides the usual ones."""
    token_file = tmp_path / "oidc-token"
    token_file.write_text(f"{SHORT_LIVED}\n", encoding="utf-8")
    return {
        "worker_mode": "separate",
        "worker_sleeps": True,
        "vercel_worker_token": SecretStr(TOKEN),
        "vercel_project_id": "prj_test",
        "vercel_region": "sin1",
        "vercel_deployment_id": "dpl_test",
        "vercel_oidc_token_file": str(token_file),
    }
