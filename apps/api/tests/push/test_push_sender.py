"""What is asked of a push service, and what each of its answers leads to (ADR 0048)."""

import json
import logging
from datetime import timedelta

import httpx
import pytest

from src.core.access_log import quiet_http_clients
from src.core.database import utcnow
from src.core.web_push import decode, new_private_key
from src.jobs import tasks
from src.models import PushSubscription
from src.services.push_sender import PROJECT_URL, PushMessage, PushSender
from tests.conftest import TEST_SETTINGS
from tests.push.conftest import Phone, Phones

HELLO = PushMessage(title="Scout needs your yes", body="Send an email", path="/approvals/1", tag="approval:1")


def _device(phone: Phone) -> PushSubscription:
    given = phone.subscription()
    return PushSubscription(endpoint=given["endpoint"], **given["keys"], name=given["name"])


def _answers(sender: PushSender, status: int, headers: dict[str, str] | None = None) -> list[httpx.Request]:
    """The push service answers this; what it was asked is collected."""
    asked: list[httpx.Request] = []

    def answer(request: httpx.Request) -> httpx.Response:
        asked.append(request)
        return httpx.Response(status, headers=headers)

    sender.transport = httpx.MockTransport(answer)
    return asked


async def test_the_request_is_what_push_services_expect() -> None:
    phone, sender = Phone("iPhone"), PushSender(TEST_SETTINGS)
    asked = _answers(sender, 201)

    delivery = await sender.send(_device(phone), HELLO, key=new_private_key(), now=utcnow())

    assert delivery.state == "sent"
    (request,) = asked
    phone.receive(request)
    assert phone.shown[0]["title"] == "Scout needs your yes"
    assert request.headers["content-encoding"] == "aes128gcm"
    assert request.headers["ttl"] == str(12 * 60 * 60)
    assert request.headers["urgency"] == "normal"
    assert len(request.headers["topic"]) == 32 and "approval" not in request.headers["topic"]
    claims = json.loads(decode(request.headers["authorization"].split("t=")[1].split(".")[1]))
    assert claims["aud"] == "https://push.example.net"
    assert claims["sub"] == PROJECT_URL  # this server's own address is only http://localhost


@pytest.mark.parametrize(
    ("status", "state"),
    [
        *((status, "sent") for status in (200, 201, 202)),
        *((status, "gone") for status in (404, 410)),
        *((status, "later") for status in (429, 500, 503)),
        *((status, "refused") for status in (301, 400, 403, 413)),
    ],
)
async def test_each_answer_has_its_meaning(status: int, state: str) -> None:
    sender = PushSender(TEST_SETTINGS)
    headers = {"location": "http://169.254.169.254/", "retry-after": "90"}
    asked = _answers(sender, status, headers)

    delivery = await sender.send(_device(Phone("iPhone")), HELLO, key=new_private_key(), now=utcnow())

    assert delivery.state == state
    assert len(asked) == 1  # a redirect is never followed
    assert delivery.wait == (timedelta(seconds=90) if state == "later" else timedelta(0))


async def test_an_address_inside_the_network_is_never_called() -> None:
    """Also where a self-hoster lets model servers be private: a push service never is."""
    sender = PushSender(TEST_SETTINGS)  # these settings allow private model servers

    async def inside(_host: str) -> list[str]:
        return ["10.0.0.7"]

    sender.resolve = inside
    delivery = await sender.send(_device(Phone("iPhone")), HELLO, key=new_private_key(), now=utcnow())
    assert delivery.state == "gone"

    async def not_found(_host: str) -> list[str]:
        raise OSError("no such host")

    sender.resolve = not_found
    delivery = await sender.send(_device(Phone("iPhone")), HELLO, key=new_private_key(), now=utcnow())
    assert delivery.state == "later"  # this server's own network can be down for a moment


async def test_a_busy_push_service_is_asked_again_and_then_let_go(phones: Phones) -> None:
    phone = await phones.switch_on()
    approval = await phones.team.approval(await phones.team.run(status="waiting_approval"), phones.team.alis_chat)
    phones.answer = lambda _request: httpx.Response(503, headers={"retry-after": "300"})
    before = utcnow()
    await phones.tell("approval", approval)

    (again,) = phones.queue.jobs
    assert again.run_at is not None and again.run_at - before >= timedelta(seconds=300)
    assert again.lock is None  # waiting with the person's lock, it would hold up what comes after it
    phones.answer = None
    await phones.run_jobs(later=True)
    assert len(phone.shown) == 1 and phones.queue.jobs == []

    phones.answer = lambda _request: httpx.Response(503)
    await phones.tell(
        "approval", await phones.team.approval(await phones.team.run(status="waiting_approval"), phones.team.alis_chat)
    )
    tries = 0
    while phones.queue.jobs:
        await phones.run_jobs(later=True)
        tries += 1
    assert tries == 4


async def test_a_persons_devices_are_sent_to_one_at_a_time(phones: Phones) -> None:
    """Ten addresses that hardly answer take one place of the worker, not all of them."""
    for name in ("iPhone", "iPad"):
        await phones.team.sign_in("ali@acme.dev")
        await phones.switch_on(name)
    approval = await phones.team.approval(await phones.team.run(status="waiting_approval"), phones.team.alis_chat)

    await tasks.tell_people(phones.env, kind="approval", subject_id=str(approval))

    assert [job.lock for job in phones.queue.jobs] == [f"push:{phones.team.ali}"] * 2


@pytest.mark.parametrize("host", ["a..com", f"{'a' * 64}.com", "xn--", "xn--a.com", "[v1.a]"])
async def test_an_address_saved_before_it_was_refused_is_given_up(host: str) -> None:
    sender = PushSender(TEST_SETTINGS)
    device = _device(Phone("iPhone", address=f"https://{host}/x"))

    delivery = await sender.send(device, HELLO, key=new_private_key(), now=utcnow())

    assert delivery.state in ("gone", "later")  # never an error that ends the job


async def test_the_address_is_a_secret_the_logs_never_show(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.INFO)
    logging.getLogger("httpx").setLevel(logging.NOTSET)
    quiet_http_clients()
    phone, sender = Phone("iPhone"), PushSender(TEST_SETTINGS)
    for status in (201, 403, 503):
        _answers(sender, status)
        await sender.send(_device(phone), HELLO, key=new_private_key(), now=utcnow())

    assert phone.address.rpartition("/")[2] not in caplog.text


async def test_a_device_that_is_gone_is_forgotten(phones: Phones) -> None:
    await phones.switch_on()
    phones.answer = lambda _request: httpx.Response(410)

    await phones.tell(
        "approval", await phones.team.approval(await phones.team.run(status="waiting_approval"), phones.team.alis_chat)
    )

    assert (await phones.team.client.get("/api/v1/push")).json()["devices"] == []
