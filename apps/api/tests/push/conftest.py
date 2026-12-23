"""Ali and Sara's team (tests/away), with phones: a browser's keys, and the push services that answer."""

import json
import uuid
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass, field
from datetime import timedelta
from typing import Any

import httpx
import pytest
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from src.core.database import utcnow
from src.core.web_push import encode
from src.jobs import tasks
from src.jobs.local import LocalQueue
from src.jobs.queue import Job, JobEnv
from src.models import PushNotice, Session
from src.runtime.runner import RunManager
from tests.away.conftest import Team, make_team
from tests.conftest import TEST_SETTINGS, FakeEmailSender, FakeProviders, api_client

PUSH_HOST = "push.example.net"


@dataclass
class Phone:
    """A browser's side of Web Push: its keys, and what reached it, decrypted as RFC 8291 says."""

    name: str
    address: str = field(default_factory=lambda: f"https://{PUSH_HOST}/{uuid.uuid4().hex}")
    key: ec.EllipticCurvePrivateKey = field(default_factory=lambda: ec.generate_private_key(ec.SECP256R1()))
    secret: bytes = field(default_factory=lambda: uuid.uuid4().bytes)
    shown: list[dict[str, Any]] = field(default_factory=list)
    requests: list[httpx.Request] = field(default_factory=list)

    @property
    def point(self) -> bytes:
        return self.key.public_key().public_bytes(Encoding.X962, PublicFormat.UncompressedPoint)

    def subscription(self) -> dict[str, Any]:
        keys = {"p256dh": encode(self.point), "auth": encode(self.secret)}
        return {"endpoint": self.address, "keys": keys, "name": self.name}

    def receive(self, request: httpx.Request) -> None:
        body = request.content
        salt, sender = body[:16], body[21:86]
        shared = self.key.exchange(ec.ECDH(), ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), sender))

        def derive(secret: bytes, salt: bytes, info: bytes, length: int) -> bytes:
            return HKDF(algorithm=hashes.SHA256(), length=length, salt=salt, info=info).derive(secret)

        material = derive(shared, self.secret, b"WebPush: info\x00" + self.point + sender, 32)
        key = derive(material, salt, b"Content-Encoding: aes128gcm\x00", 16)
        nonce = derive(material, salt, b"Content-Encoding: nonce\x00", 12)
        plain = AESGCM(key).decrypt(nonce, body[86:], None)
        assert plain.endswith(b"\x02")
        self.requests.append(request)
        self.shown.append(json.loads(plain[:-1]))


class RecordedQueue(LocalQueue):
    """Keeps the jobs, so a test runs them when it wants."""

    def __init__(self) -> None:
        super().__init__(tasks.JOBS)
        self.jobs: list[Job] = []

    async def defer(self, job: Job, *, db: AsyncSession | None = None) -> None:
        self.jobs.append(job)


@dataclass
class Phones:
    team: Team
    services: FakeProviders
    queue: RecordedQueue
    phones: dict[str, Phone] = field(default_factory=dict)  # by address
    answer: Callable[[httpx.Request], httpx.Response] | None = None  # instead of "taken"

    @property
    def runs(self) -> RunManager:
        manager: RunManager = self.team.app.state.runs
        return manager

    @property
    def env(self) -> JobEnv:
        return JobEnv(
            runs=self.runs,
            queue=self.queue,
            sessionmaker=self.runs.sessionmaker,
            settings=TEST_SETTINGS,
        )

    def handle(self, request: httpx.Request) -> httpx.Response:
        if self.answer is not None:
            return self.answer(request)
        self.phones[str(request.url)].receive(request)
        return httpx.Response(201)

    async def switch_on(self, name: str = "iPhone") -> Phone:
        """The signed-in person's device, with notifications on."""
        phone = Phone(name)
        self.phones[phone.address] = phone
        answer = await self.team.client.put("/api/v1/push/device", json=phone.subscription())
        assert answer.status_code == 200, answer.text
        return phone

    async def tell(self, kind: str, subject_id: uuid.UUID) -> None:
        """The job a run defers, then all it leads to (but not what is for later)."""
        await tasks.tell_people(self.env, kind=kind, subject_id=str(subject_id))
        await self.run_jobs()

    async def run_jobs(self, *, later: bool = False) -> None:
        """What is due and all it leads to; with `later`, also what waits for its time now."""
        due = [job for job in self.queue.jobs if later or job.run_at is None]
        while due:
            self.queue.jobs = [job for job in self.queue.jobs if job not in due]
            for job in due:
                await tasks.JOBS.tasks[job.task].handler(self.env, **job.args)
            due = [job for job in self.queue.jobs if job.run_at is None]

    async def looked(self, user_id: uuid.UUID, ago: timedelta) -> None:
        async with self.team.db() as db:
            await db.execute(update(Session).where(Session.user_id == user_id).values(looked_at=utcnow() - ago))
            await db.commit()

    async def told(self) -> list[tuple[uuid.UUID, str]]:
        async with self.team.db() as db:
            rows = await db.execute(select(PushNotice.user_id, PushNotice.kind).order_by(PushNotice.created_at))
            return [(row.user_id, row.kind) for row in rows]


@pytest.fixture
async def phones(outbox: FakeEmailSender, providers: FakeProviders) -> AsyncIterator[Phones]:
    async with api_client(TEST_SETTINGS, providers, outbox) as (app, client):
        found = Phones(await make_team(app, client), providers, RecordedQueue())
        providers.answer(PUSH_HOST, handler=found.handle)
        yield found
