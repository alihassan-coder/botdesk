"""What BotDesk asks of Vercel (src/core/vercel.py), against a fake one: the right questions, a token nobody sees."""

import logging
from datetime import timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest

from src.core.config import Settings
from src.core.database import utcnow
from src.core.vercel import Vercel, VercelTrouble, missing_to_sleep, missing_to_wake
from tests.conftest import TEST_SETTINGS
from tests.support.vercel_fake import SHORT_LIVED, TOKEN, FakeVercel, it_sleeps


def _settings(tmp_path: Path, **changes: Any) -> Settings:
    return TEST_SETTINGS.model_copy(update={**it_sleeps(tmp_path), **changes})


async def test_it_asks_for_a_number_of_workers(tmp_path: Path) -> None:
    fake = FakeVercel()  # it checks the address and the token
    vercel = Vercel(_settings(tmp_path), fake.transport)
    await vercel.run_workers(1)
    await vercel.run_workers(0)
    assert fake.asked == [1, 0]


async def test_a_team_is_named_where_the_token_needs_it(tmp_path: Path) -> None:
    seen: list[httpx.Request] = []

    def answer(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={"ok": True})

    await Vercel(_settings(tmp_path, vercel_team_id="team_test"), httpx.MockTransport(answer)).run_workers(1)
    assert dict(seen[0].url.params) == {"teamId": "team_test"}


async def test_an_alarm_is_a_message_that_comes_later(tmp_path: Path) -> None:
    fake = FakeVercel()
    at = (utcnow() + timedelta(hours=3)).replace(second=0, microsecond=0)
    await Vercel(_settings(tmp_path), fake.transport).set_alarm(at)

    (alarm,) = fake.alarms
    delay = int(alarm["vqs-delay-seconds"])
    assert 3 * 3600 - 61 <= delay <= 3 * 3600
    assert int(alarm["vqs-retention-seconds"]) == delay + 3600  # it isn't thrown away before it's due
    assert alarm["vqs-idempotency-key"] == f"wake-{at:%Y%m%d%H%M}"  # the same minute twice is one alarm
    assert alarm["vqs-deployment-id"] == "dpl_test"


async def test_a_rehearsal_is_an_alarm_that_rings_now_with_a_mark(tmp_path: Path) -> None:
    fake = FakeVercel()
    now = utcnow()
    vercel = Vercel(_settings(tmp_path), fake.transport)
    await vercel.set_alarm(now, mark="dpl_test:some-mark")
    await vercel.set_alarm(now)

    rehearsal, alarm = fake.alarms
    assert (rehearsal["mark"], rehearsal["vqs-delay-seconds"]) == ("dpl_test:some-mark", "0")
    assert "mark" not in alarm
    # Two with one key are one message: neither may take the other's place, nor another version's.
    assert rehearsal["vqs-idempotency-key"] == f"rehearse-dpl_test-{now:%Y%m%d%H%M}"
    assert "some-mark" not in rehearsal["vqs-idempotency-key"]


@pytest.mark.parametrize("trouble", ["refused", "unreachable"])
async def test_the_token_is_in_no_error_and_no_log(
    trouble: str, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    def answer(request: httpx.Request) -> httpx.Response:
        if trouble == "refused":
            return httpx.Response(403, json={"error": {"message": f"No such token: {TOKEN}"}})
        raise httpx.ConnectError(f"Failed with {request.headers['authorization']}")

    vercel = Vercel(_settings(tmp_path), httpx.MockTransport(answer))
    with caplog.at_level(logging.DEBUG), pytest.raises(VercelTrouble) as error:
        await vercel.run_workers(1)
    assert error.value.__context__ is None or error.value.__suppress_context__  # what httpx said isn't logged with it
    for secret in (TOKEN, SHORT_LIVED):
        assert secret not in f"{error.value!s}{error.value!r}{caplog.text}"
        assert secret not in repr(vercel.settings)


def test_it_says_what_is_missing(tmp_path: Path) -> None:
    whole = _settings(tmp_path, database_url="postgresql://test@localhost/test")
    assert missing_to_sleep(whole) == []
    assert "DATABASE_URL (Postgres)" in missing_to_wake(TEST_SETTINGS)
    without = whole.model_copy(update={"vercel_project_id": "", "vercel_oidc_token_file": ""})
    assert missing_to_wake(without) == ["VERCEL_PROJECT_ID"]
    assert missing_to_sleep(without) == ["VERCEL_PROJECT_ID", "VERCEL_OIDC_TOKEN_FILE"]
