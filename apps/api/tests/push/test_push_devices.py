"""Switching notifications on for a device, trying it, and every way it ends (ADR 0048)."""

import uuid
from datetime import timedelta
from typing import Any

import httpx
import pytest
from sqlalchemy import func, select, update

from src.core.database import utcnow
from src.models import PushKey, PushSettings, PushSubscription, Session
from src.services import push_service
from tests.push.conftest import Phone, Phones

PUSH = "/api/v1/push"


async def _read(phones: Phones) -> dict[str, Any]:
    answer = await phones.team.client.get(PUSH)
    assert answer.status_code == 200, answer.text
    found: dict[str, Any] = answer.json()
    return found


async def _count(phones: Phones) -> int:
    async with phones.team.db() as db:
        return await db.scalar(select(func.count()).select_from(PushSubscription)) or 0


async def test_nothing_is_set_up_and_the_servers_key_stays_the_same_and_secret(phones: Phones) -> None:
    first, second = await _read(phones), await _read(phones)

    assert first == second
    assert first["kinds"] == {"approvals": True, "finished": True, "stuck": True}
    assert first["devices"] == []
    async with phones.team.db() as db:
        (key,) = await db.scalars(select(PushKey))
        private = await push_service.private_key(db, phones.runs.push.box)
    assert private is not None and private not in key.encrypted_private_key
    assert first["publicKey"] == key.public_key


async def test_a_device_is_on_until_its_person_signs_out_there(phones: Phones) -> None:
    client = phones.team.client
    await phones.switch_on("iPhone")
    on_iphone = dict(client.cookies)
    await phones.team.sign_in("ali@acme.dev")
    await phones.switch_on("Chrome on Windows")

    devices = (await _read(phones))["devices"]
    assert [(device["name"], device["thisDevice"]) for device in devices] == [
        ("Chrome on Windows", True),
        ("iPhone", False),
    ]

    assert (await client.post("/api/v1/auth/sign-out")).status_code == 204
    client.cookies.update(on_iphone)
    assert [device["name"] for device in (await _read(phones))["devices"]] == ["iPhone"]


async def test_a_new_password_signs_the_other_devices_out_of_notifications_too(phones: Phones) -> None:
    from tests.conftest import PASSWORD

    await phones.switch_on("Lost phone")
    await phones.team.sign_in("ali@acme.dev")
    await phones.switch_on("This laptop")

    changed = await phones.team.client.post(
        "/api/v1/auth/change-password", json={"currentPassword": PASSWORD, "newPassword": "another-good-password"}
    )
    assert changed.status_code == 200, changed.text

    assert [device["name"] for device in (await _read(phones))["devices"]] == ["This laptop"]


async def test_a_sign_in_that_ran_out_hears_nothing(phones: Phones) -> None:
    phone = await phones.switch_on()
    approval = await phones.team.approval(await phones.team.run(status="waiting_approval"), phones.team.alis_chat)
    async with phones.team.db() as db:
        await db.execute(update(Session).values(expires_at=utcnow() - timedelta(minutes=1)))
        await db.commit()

    await phones.tell("approval", approval)

    assert phone.shown == []


async def test_switching_on_again_changes_nothing_and_a_new_address_replaces_the_old(phones: Phones) -> None:
    phone = await phones.switch_on()
    before = (await _read(phones))["devices"]
    again = await phones.team.client.put(f"{PUSH}/device", json=phone.subscription())
    assert again.json()["devices"] == before

    await phones.switch_on("iPhone")  # the browser gave this device another address
    assert await _count(phones) == 1


async def test_a_phone_someone_else_used_before_is_theirs_no_more(phones: Phones) -> None:
    phone = await phones.switch_on()
    await phones.team.sign_in("sara@acme.dev")
    taken = await phones.team.client.put(f"{PUSH}/device", json=phone.subscription())
    assert taken.status_code == 200, taken.text

    await phones.tell(
        "approval", await phones.team.approval(await phones.team.run(status="waiting_approval"), phones.team.alis_chat)
    )

    assert phone.shown == []  # Ali's approval doesn't show on Sara's phone
    assert await _count(phones) == 1


async def test_switching_off_here_or_for_another_of_your_devices_only(phones: Phones) -> None:
    client = phones.team.client
    await phones.switch_on()
    (device,) = (await _read(phones))["devices"]
    await phones.team.sign_in("sara@acme.dev")
    assert (await client.delete(f"{PUSH}/devices/{device['id']}")).status_code == 404
    await phones.team.sign_in("ali@acme.dev")  # another device of his

    assert (await client.delete(f"{PUSH}/devices/{device['id']}")).status_code == 204

    assert (await _read(phones))["devices"] == []


async def test_a_person_has_at_most_ten_devices(phones: Phones) -> None:
    for number in range(push_service.MAX_DEVICES + 1):
        async with phones.team.db() as db:  # signing in that often is limited
            db.add(
                session := Session(
                    token_hash=uuid.uuid4().hex, user_id=phones.team.ali, expires_at=utcnow() + timedelta(days=1)
                )
            )
            await db.flush()
            phone = Phone(f"Phone {number}").subscription()
            device = push_service.NewDevice(phone["endpoint"], **phone["keys"], name=phone["name"])
            await push_service.switch_on(db, user_id=phones.team.ali, session=session.id, device=device)
            await db.commit()

    names = [device["name"] for device in (await _read(phones))["devices"]]
    assert len(names) == push_service.MAX_DEVICES
    assert "Phone 0" not in names  # the oldest made room


@pytest.mark.parametrize(
    "address",
    ["http://push.example.net/x", "https://push.example.net:22/x", "https://a:b@push.example.net/x", "file:///etc"],
)
async def test_an_address_no_browser_gives_out_is_refused(phones: Phones, address: str) -> None:
    subscription = Phone("iPhone").subscription() | {"endpoint": address}

    refused = await phones.team.client.put(f"{PUSH}/device", json=subscription)

    assert (refused.status_code, refused.json()["detail"]) == (400, push_service.NOT_A_DEVICE)
    assert await _count(phones) == 0


async def test_trying_it_reaches_this_device_only(phones: Phones) -> None:
    other = await phones.switch_on("Pixel")
    await phones.team.sign_in("ali@acme.dev")
    assert (await phones.team.client.post(f"{PUSH}/test")).status_code == 404  # not on here yet
    here = await phones.switch_on("iPhone")

    assert (await phones.team.client.post(f"{PUSH}/test")).status_code == 204

    assert [shown["title"] for shown in here.shown] == ["This is BotDesk"]
    assert other.shown == []


async def test_trying_a_device_that_is_gone_says_so_and_forgets_it(phones: Phones) -> None:
    await phones.switch_on()
    phones.answer = lambda _request: httpx.Response(503)
    busy = await phones.team.client.post(f"{PUSH}/test")
    assert busy.status_code == 409 and "Try again" in busy.json()["detail"]
    assert await _count(phones) == 1

    phones.answer = lambda _request: httpx.Response(410)
    gone = await phones.team.client.post(f"{PUSH}/test")

    assert gone.status_code == 409 and "Switch them on again" in gone.json()["detail"]
    assert await _count(phones) == 0


async def test_trying_it_over_and_over_is_stopped(phones: Phones) -> None:
    await phones.switch_on()
    statuses = [(await phones.team.client.post(f"{PUSH}/test")).status_code for _ in range(8)]
    assert statuses[:6] == [204] * 6 and statuses[-1] == 429


async def test_a_new_secret_key_makes_a_new_key_and_devices_start_over(phones: Phones) -> None:
    await phones.switch_on()
    before = (await _read(phones))["publicKey"]
    async with phones.team.db() as db:
        await db.execute(update(PushKey).values(encrypted_private_key="written-with-another-secret-key"))
        await db.commit()

    after = await _read(phones)

    assert after["publicKey"] != before
    assert after["devices"] == []  # the browser tied them to the old key; the web switches them on again


async def test_the_first_two_switches_pressed_together_are_both_saved(
    phones: Phones, monkeypatch: pytest.MonkeyPatch
) -> None:
    url = f"{PUSH}/kinds"
    assert (await phones.team.client.patch(url, json={"finished": False})).status_code == 200

    async def before_the_other(_db: object, user_ids: list[uuid.UUID]) -> dict[uuid.UUID, PushSettings]:
        return {one: PushSettings(user_id=one, approvals=True, finished=True, stuck=True) for one in user_ids}

    with monkeypatch.context() as pressed_together:
        pressed_together.setattr(push_service, "settings_of", before_the_other)
        assert (await phones.team.client.patch(url, json={"stuck": False})).status_code == 200

    assert (await _read(phones))["kinds"] == {"approvals": True, "finished": False, "stuck": False}


async def test_looking_is_said_per_device_and_ends_when_they_look_away(phones: Phones) -> None:
    async def looking() -> bool:
        async with phones.team.db() as db:
            return bool(await push_service.looking_now(db, [phones.team.ali], utcnow()))

    client = phones.team.client
    assert not await looking()
    assert (await client.post(f"{PUSH}/looking", json={"looking": True})).status_code == 204
    assert await looking()
    assert (await client.post(f"{PUSH}/looking", json={"looking": False})).status_code == 204
    assert not await looking()


async def test_everything_needs_a_sign_in(phones: Phones) -> None:
    client = phones.team.client
    client.cookies.clear()
    subscription = Phone("iPhone").subscription()
    answers = [
        await client.get(PUSH),
        await client.put(f"{PUSH}/device", json=subscription),
        await client.delete(f"{PUSH}/devices/{uuid.uuid4()}"),
        await client.patch(f"{PUSH}/kinds", json={"stuck": False}),
        await client.post(f"{PUSH}/test"),
        await client.post(f"{PUSH}/looking", json={"looking": True}),
    ]
    assert {answer.status_code for answer in answers} == {401}
