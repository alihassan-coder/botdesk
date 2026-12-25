"""What a line says about Undo (ADR 0051): what's still offered, and what came of it."""

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from src.services import undo_marks
from src.services.undo_marks import Mark, refreshed, shown, touch

NOON = datetime(2026, 12, 23, 12, 0, tzinfo=UTC)


def done(state: str, *, at: int = 0, by: str = "Ali", detail: str | None = None) -> Mark:
    return Mark(uuid.uuid4().hex, state=state, detail=detail, by_id="1", by_name=by, at=NOON + timedelta(minutes=at))


def test_the_newest_hundred_are_offered_first() -> None:
    marks = [Mark(str(n), can_undo=True) for n in range(120)]
    offer = {"actionIds": [str(n) for n in range(119, 19, -1)], "removes": []}
    assert shown(marks) == {"undo": offer, "undone": None}


def test_the_files_that_would_go_are_named_once_and_only_while_offered() -> None:
    a, b = Mark("1", can_undo=True, removes=("a.md",)), Mark("2", can_undo=True, removes=("b.md",))
    settled = Mark("3", state="undone", by_id="1", at=NOON)
    assert shown([a, a, settled, b])["undo"]["removes"] == ["b.md", "a.md"]


def test_one_that_failed_is_still_offered_and_isnt_undone() -> None:
    assert shown([Mark("1", can_undo=True, state="failed", by_id="1", at=NOON)])["undone"] is None


def test_the_last_one_to_undo_some_is_named() -> None:
    both = shown([done("undone", at=5, by="Sara"), done("undone", at=1), Mark("3", can_undo=True)])
    assert both["undo"] == {"actionIds": ["3"], "removes": []}
    assert both["undone"] == {
        "count": 2,
        "by": {"id": "1", "name": "Sara"},
        "at": "2026-12-23T12:05:00Z",
        "detail": None,
    }


def test_what_stays_is_said_with_its_own_words_for_one_and_counted_for_more() -> None:
    assert shown([done("kept", detail="It was edited since.")])["undone"]["detail"] == "It was edited since."
    several = shown([done("kept", detail="It was edited since.") for _ in range(3)])["undone"]
    assert (several["count"], several["detail"]) == (
        0,
        "All 3 stay as they are: they changed since, or can't be put back any more.",
    )


def test_places_touch_when_one_is_around_the_other() -> None:
    thread, inbox, starred = ("t1",), ("t1", "INBOX"), ("t1", "STARRED")
    assert touch([thread], [inbox]) and touch([inbox], [thread]) and touch([starred, inbox], [inbox])
    assert not touch([inbox], [starred]) and not touch([inbox], [("t2",)]) and not touch([], [thread])


def test_only_rows_that_speak_of_undoing_change() -> None:
    old: dict[str, Any] = {"title": "Old", "actionId": "1"}
    found = {"title": "Found", "actionId": "1", "actionIds": ["1"]}
    mine = {"title": "Mine", "actionIds": ["1"], "undo": {"actionIds": ["1"]}, "undone": None}
    gone = {"title": "Gone", "actionIds": ["2"], "undo": {"actionIds": ["2"]}, "undone": None}
    receipt = {"type": "receipt", "rows": [old, found, mine, gone]}
    after = refreshed(receipt, {"1": Mark("1", state="undone", by_id="1", by_name="Ali", at=NOON)})
    assert after["rows"][0] == old and after["rows"][1] == found and after["rows"][3] == gone
    assert after["rows"][2]["undo"] is None and after["rows"][2]["undone"]["count"] == 1
    assert receipt["rows"][2] == mine  # the old one isn't changed


def test_somebody_whose_account_is_gone() -> None:
    class Row:
        id, undo_state, undo_detail, undo_by, undo_at = "1", "undone", None, uuid.uuid4(), NOON

    mark = undo_marks.mark(Row, None, worked=True, by_name=None)
    assert shown([mark])["undone"]["by"] == {"id": None, "name": "Someone"}
