"""Prices that change on a known date switch by themselves: the price used is the one in effect
when the call is made (docs/ROADMAP.md lists the changes)."""

import uuid
from datetime import UTC, date, datetime, timedelta, timezone
from typing import Any, cast

from src.model_providers import Pricing
from src.runtime.chat_model import ModelResolver
from src.services import pricing
from tests.conftest import TEST_SETTINGS

BEFORE_JANUARY = datetime(2026, 12, 31, 23, 59, tzinfo=UTC)
JANUARY_FIRST = datetime(2027, 1, 1, 0, 0, tzinfo=UTC)
FLASH_NOW = Pricing(0.75, 3.75, cache_read_per_mtok=0.075)
FLASH_FROM_JANUARY = Pricing(1.50, 7.50, cache_read_per_mtok=0.15)


def test_gemini_flash_doubles_on_january_first() -> None:
    for model in ("gemini-3.8-flash", "models/gemini-3.6-flash"):
        assert pricing.table_price("gemini", model, at=BEFORE_JANUARY) == FLASH_NOW
        assert pricing.table_price("gemini", model, at=JANUARY_FIRST) == FLASH_FROM_JANUARY


def test_gemini_models_google_answers_with_another_one_have_no_price() -> None:
    assert pricing.table_price("gemini", "gemini-2.5-pro") is None
    assert pricing.table_price("gemini", "gemini-2.5-flash") is None
    # Its sibling isn't affected.
    assert pricing.table_price("gemini", "gemini-2.5-flash-lite") == Pricing(0.10, 0.40, cache_read_per_mtok=0.01)


def test_a_change_takes_effect_at_utc_midnight_whatever_the_time_zone_of_the_moment() -> None:
    karachi = timezone(timedelta(hours=5))
    # 04:59 in Karachi on 1 January is still 31 December in UTC.
    new_year = datetime(2027, 1, 1, 4, 59, tzinfo=karachi)
    assert pricing.table_price("gemini", "gemini-3.8-flash", at=new_year) == FLASH_NOW


def test_unchanged_models_keep_their_price_and_the_default_moment_is_now() -> None:
    sonnet = Pricing(2.0, 10.0, cache_read_per_mtok=0.10, cache_write_per_mtok=2.50)
    assert pricing.table_price("anthropic", "claude-sonnet-5-5", at=JANUARY_FIRST) == sonnet
    assert pricing.table_price("anthropic", "claude-sonnet-5-5") == sonnet


def test_every_dated_entry_starts_at_the_beginning_and_runs_oldest_first() -> None:
    """A step list out of order would quietly price calls with the wrong step, so the table is
    checked: each list starts at `date.min` (a price before any change) and its dates only grow."""
    for provider, models in pricing.PRICE_TABLE.items():
        for model, entry in models.items():
            if isinstance(entry, Pricing):
                continue
            days = [effective_from for effective_from, _ in entry]
            assert days[0] == date.min, f"{provider}:{model}"
            assert days == sorted(set(days)), f"{provider}:{model}"


async def test_a_call_is_priced_at_the_moment_it_is_made() -> None:
    """The run asks for the price right before each model call (`ModelResolver.price`), so a call
    on 1 January uses January's price even if the run started in December."""
    moment = [BEFORE_JANUARY]
    resolver = ModelResolver(TEST_SETTINGS, cast(Any, None), cast(Any, None), now=lambda: moment[0])
    org = uuid.uuid4()
    assert (await resolver.price(org, "gemini:gemini-3.8-flash")).pricing == FLASH_NOW
    moment[0] = JANUARY_FIRST
    assert (await resolver.price(org, "gemini:gemini-3.8-flash")).pricing == FLASH_FROM_JANUARY
    assert (await resolver.price(org, "gemini:gemini-2.5-pro")).pricing is None
