"""What a person's answer does (ADR 0062), over HTTP on SQLite: nothing is learned without a yes to the exact words,
a person's own lesson touches nobody else, and every yes can be taken back."""

import uuid
from datetime import timedelta
from unittest.mock import ANY

import pytest
from sqlalchemy import select, update

from src.core.database import utcnow
from src.models import Lesson, RunEvent
from src.services import lesson_service
from tests.lessons.conftest import DISCOUNT, School


async def test_the_card_asks_the_person_who_corrected_the_bot(school: School) -> None:
    lesson = await school.suggest()
    (card,) = await school.cards(school.team.alis_chat)
    assert (card["id"], card["status"], card["text"]) == (lesson, "suggested", DISCOUNT)
    assert (card["canAnswer"], card["forEveryone"], card["about"]) == (True, False, "Send an email")
    assert await school.kept() == []  # not before a yes

    (*_, message) = (await school.team.client.get(f"{school.org}/threads/{school.team.alis_chat}/messages")).json()
    assert message["author"] == {"type": "system", "id": None}
    assert message["parts"][1] == {"type": "lesson", "lessonId": lesson}


async def test_yes_keeps_it_for_their_own_chats(school: School) -> None:
    answered = await school.answer(await school.suggest())
    assert answered.status_code == 200, answered.text
    assert (answered.json()["status"], answered.json()["forEveryone"]) == ("kept", False)
    assert await school.kept() == [DISCOUNT]
    # Sara's bot works as it did, and her page says nothing about it.
    await school.as_sara()
    page = await school.page()
    assert (page["kept"], page["gone"], page["room"]["own"]["lessons"]) == ([], [], 0)


async def test_they_may_teach_everyone_instead_in_their_own_words(school: School) -> None:
    lesson = await school.taught(forEveryone=True)
    await school.as_sara()
    (kept,) = (await school.page())["kept"]
    assert (kept["id"], kept["text"], kept["forEveryone"]) == (lesson, DISCOUNT, True)
    assert (kept["taughtBy"], kept["canChange"], kept["threadId"]) == (str(school.team.ali), True, None)

    await school.as_ali()
    other = await school.suggest("Sign with the team's name.")
    edited = (await school.answer(other, text="  Sign as\nThe Acme team. ")).json()
    assert edited["text"] == "Sign as The Acme team."


async def test_just_once_keeps_nothing_and_isnt_the_last_word(school: School) -> None:
    lesson = await school.suggest()
    assert (await school.answer(lesson, "just-once")).json()["status"] == "declined"
    assert await school.kept() == []
    again = await school.answer(lesson, "just-once")
    assert (again.status_code, again.json()["detail"]) == (409, lesson_service.ANSWERED)
    assert (await school.answer(lesson)).json()["status"] == "kept"
    assert (await school.answer(lesson)).status_code == 409


async def test_only_the_person_who_corrected_it_answers(school: School) -> None:
    group = await school.group()
    lesson = await school.suggest(chat=group)
    private = await school.suggest("Write in German.")
    await school.as_sara()
    (card,) = await school.cards(group)
    assert (card["forEveryone"], card["canAnswer"]) == (True, False)  # in a group it's for everyone in it
    refused = await school.answer(lesson)
    assert (refused.status_code, refused.json()["detail"]) == (403, lesson_service.ONLY_WHO_CORRECTED)
    assert (await school.answer(private)).status_code == 404
    alis = await school.team.client.get(f"{school.org}/lessons", params={"threadId": str(school.team.alis_chat)})
    assert alis.status_code == 404


async def test_what_someone_keeps_for_themselves_in_a_group_is_theirs(school: School) -> None:
    group = await school.group()
    lesson = await school.suggest(chat=group)
    assert (await school.answer(lesson, forEveryone=False, text="Something of mine.")).status_code == 200
    await school.as_sara()
    (card,) = await school.cards(group)
    assert (card["status"], card["text"], card["canChange"]) == ("kept", "", False)


async def test_a_member_changes_and_removes_only_their_own_and_everyones(school: School) -> None:
    alis = await school.taught("Write in German.")
    everyones = await school.taught(forEveryone=True)
    await school.as_sara()
    assert (await school.team.client.patch(f"{school.org}/lessons/{alis}", json={"text": "x"})).status_code == 404
    assert (await school.team.client.delete(f"{school.org}/lessons/{alis}")).status_code == 404
    changed = await school.team.client.patch(f"{school.org}/lessons/{everyones}", json={"text": "Offer at most 5%."})
    assert changed.status_code == 200, changed.text
    # Ali sees what changed, and who did it.
    await school.as_ali()
    (first, _) = (await school.page())["kept"]
    assert (first["text"], first["changedBy"]) == ("Offer at most 5%.", str(school.team.sara))
    assert first["changedAt"] is not None


async def test_a_removed_lesson_can_be_put_back(school: School) -> None:
    lesson = await school.taught(forEveryone=True)
    await school.as_sara()
    assert (await school.team.client.delete(f"{school.org}/lessons/{lesson}")).json()["status"] == "removed"
    await school.as_ali()
    page = await school.page()
    assert page["kept"] == []
    assert [(gone["id"], gone["changedBy"]) for gone in page["gone"]] == [(lesson, str(school.team.sara))]
    assert (await school.answer(lesson)).json()["forEveryone"] is True
    page = await school.page()
    assert ([each["id"] for each in page["kept"]], page["gone"]) == ([lesson], [])


async def test_the_opposite_of_a_kept_lesson_takes_its_place(school: School) -> None:
    old = await school.taught("Always offer 10% discount.")
    new = await school.suggest("Never offer a discount.", replaces=old)
    (card, _) = await school.cards(school.team.alis_chat)
    old_one = {"id": old, "text": "Always offer 10% discount.", "forEveryone": False}
    assert card["replaces"] == {"everyone": [old_one], "own": [old_one]}
    assert await school.kept() == ["Always offer 10% discount."]
    await school.answer(new)
    page = await school.page()
    assert [each["text"] for each in page["kept"]] == ["Never offer a discount."]
    assert [(each["id"], each["status"]) for each in page["gone"]] == [(old, "replaced")]


TEN, FIFTEEN, TWENTY = "Offer at most 10%.", "Offer at most 15%.", "Offer at most 20%."


async def test_putting_a_replaced_one_back_takes_away_the_one_in_its_place(school: School) -> None:
    ten = await school.taught(TEN)
    fifteen = await school.taught(FIFTEEN, replaces=ten)
    twenty = await school.taught(TWENTY, replaces=fifteen)
    (_, first) = (await school.page())["gone"]
    assert (first["id"], first["replaces"]["own"]) == (ten, [{"id": twenty, "text": TWENTY, "forEveryone": False}])

    assert (await school.answer(ten)).status_code == 200
    page = await school.page()
    assert [each["text"] for each in page["kept"]] == [TEN]
    assert {(each["id"], each["status"]) for each in page["gone"]} == {(fifteen, "replaced"), (twenty, "replaced")}
    assert (await school.answer(twenty)).status_code == 200  # and the other way round
    assert await school.kept() == [TWENTY]


async def test_two_suggested_against_the_same_one_dont_both_stay(school: School) -> None:
    ten = await school.taught(TEN)
    fifteen, twenty = await school.suggest(FIFTEEN, replaces=ten), await school.suggest(TWENTY, replaces=ten)
    await school.answer(fifteen)
    (card, *_) = await school.cards(school.team.alis_chat)
    assert (card["id"], [each["text"] for each in card["replaces"]["own"]]) == (twenty, [FIFTEEN])
    await school.answer(twenty)
    assert await school.kept() == [TWENTY]


async def test_two_that_only_look_like_opposites_can_both_stay(school: School) -> None:
    emails, reports = "Keep emails under 100 words.", "Keep reports under 100 words."
    old = await school.taught(emails, forEveryone=True)
    new = await school.suggest(reports, replaces=old)
    both = await school.answer(new, forEveryone=True, keepBoth=True, replaces=[])
    assert (both.status_code, both.json()["status"]) == (200, "kept")
    assert await school.kept() == [emails, reports]

    # They have nothing to do with each other from now on: taking one back and putting it back leaves the other.
    for lesson in (new, old):
        assert (await school.team.client.delete(f"{school.org}/lessons/{lesson}")).status_code == 200
        (gone,) = (await school.page())["gone"]
        assert gone["replaces"] == {"everyone": [], "own": []}
        assert (await school.answer(lesson)).status_code == 200
    assert sorted(await school.kept()) == [emails, reports]


async def test_keeping_both_is_for_the_question_not_for_putting_one_back(school: School) -> None:
    ten = await school.taught(TEN)
    await school.taught(FIFTEEN, replaces=ten)
    refused = await school.answer(ten, keepBoth=True, replaces=[])
    assert (refused.status_code, refused.json()["detail"]) == (400, lesson_service.ONE_OF_THEM)
    assert await school.kept() == [FIFTEEN]


async def test_putting_everyones_back_leaves_a_persons_exception(school: School) -> None:
    everyones = await school.taught(TEN, forEveryone=True)
    await school.taught(FIFTEEN, replaces=everyones)  # Ali's own, which left everyone's where it was
    await school.team.client.delete(f"{school.org}/lessons/{everyones}")
    (gone,) = (await school.page())["gone"]
    assert gone["replaces"] == {"everyone": [], "own": [{"id": ANY, "text": FIFTEEN, "forEveryone": False}]}
    assert (await school.answer(everyones)).status_code == 200
    assert await school.kept() == [TEN, FIFTEEN]


async def test_a_yes_replaces_only_the_words_the_person_read(school: School) -> None:
    old = await school.taught(TEN, forEveryone=True)
    new = await school.suggest(TWENTY, replaces=old)
    read = [{"id": old, "text": TEN}]
    await school.as_sara()
    await school.team.client.patch(f"{school.org}/lessons/{old}", json={"text": FIFTEEN})
    await school.as_ali()

    for seen in (read, []):
        refused = await school.answer(new, forEveryone=True, replaces=seen)
        assert (refused.status_code, refused.json()) == (
            409,
            {"detail": lesson_service.CHANGED, "code": lesson_service.CHANGED_CODE},
        )
    assert await school.kept() == [FIFTEEN]
    (card, _) = await school.cards(school.team.alis_chat)
    assert [each["text"] for each in card["replaces"]["everyone"]] == [FIFTEEN]
    assert (await school.answer(new, forEveryone=True)).status_code == 200
    assert await school.kept() == [TWENTY]


async def test_their_own_lesson_leaves_everyones_where_it_was(school: School) -> None:
    old = await school.taught("Always offer 10% discount.", forEveryone=True)
    await school.answer(await school.suggest("Never offer a discount.", replaces=old))
    assert await school.kept() == ["Always offer 10% discount.", "Never offer a discount."]
    await school.as_sara()
    assert await school.kept() == ["Always offer 10% discount."]


async def test_a_full_bot_asks_which_lesson_makes_way(school: School) -> None:
    alis = [await school.taught(f"Ali's rule number {n}.") for n in range(8)]
    one_more = await school.suggest("Reply within a day.")
    refused = await school.answer(one_more)
    assert (refused.status_code, refused.json()) == (
        409,
        {"detail": lesson_service.NO_ROOM_OF_YOUR_OWN, "code": lesson_service.FULL},
    )
    assert len(await school.kept()) == 8  # the no changed nothing
    assert (await school.answer(one_more, drop=[alis[3]])).status_code == 200
    room = (await school.page())["room"]
    assert (room["own"]["lessons"], room["own"]["mostLessons"], room["everyone"]["lessons"]) == (8, 8, 0)


async def test_everyones_room_and_a_persons_own_dont_block_each_other(school: School) -> None:
    alis = [await school.taught(f"Ali's rule number {n}.") for n in range(8)]
    everyones = [await school.taught(f"Everyone's rule number {n}.", forEveryone=True) for n in range(12)]
    await school.as_sara()
    hers = await school.suggest("Write to me in Urdu.", to=school.team.sara)
    refused = await school.answer(hers, forEveryone=True)
    assert (refused.status_code, refused.json()["detail"]) == (409, lesson_service.NO_ROOM_FOR_EVERYONE)
    assert (await school.answer(hers)).status_code == 200
    theirs = await school.suggest("Never write on Sundays.", to=school.team.sara)
    assert (await school.answer(theirs, forEveryone=True, drop=[alis[0]])).status_code == 404
    assert (await school.answer(theirs, forEveryone=True, drop=[everyones[0]])).status_code == 200


async def test_long_lessons_fill_it_too(school: School) -> None:
    for n in range(2):
        await school.taught(f"{n} " + "word " * 58 + "end.")
    refused = await school.answer(await school.suggest("x" * 290))
    assert refused.json()["code"] == lesson_service.FULL
    lesson = (await school.page())["kept"][0]["id"]
    # A hidden character is written out, so that it can be read: that can make it too long.
    for text, status in (("Short.", 200), ("   ", 400), ("y" * 301, 422), ("y" * 299 + "\u202e", 400)):
        changed = await school.team.client.patch(f"{school.org}/lessons/{lesson}", json={"text": text})
        assert changed.status_code == status


async def test_other_words_give_one_that_didnt_stick_a_new_start(school: School) -> None:
    lesson = await school.taught()
    async with school.team.db() as db:
        await lesson_service.didnt_stick(db, uuid.UUID(lesson), now=utcnow())
        await db.commit()
    assert (await school.page())["kept"][0]["didntStick"] is True
    await school.team.client.patch(f"{school.org}/lessons/{lesson}", json={"text": "Never go over 10% off."})
    assert (await school.page())["kept"][0]["didntStick"] is False


async def test_a_member_who_leaves_takes_their_own_lessons_along(school: School) -> None:
    await school.as_sara()
    await school.taught("Write to me in Urdu.", to=school.team.sara)
    everyones = await school.taught("Never write on Sundays.", to=school.team.sara, forEveryone=True)
    await school.suggest("Use the metric system.", to=school.team.sara)
    await school.as_ali()
    mine = await school.taught()
    gone = await school.team.client.delete(f"{school.org}/members/{school.team.sara}")
    assert gone.status_code in (200, 204), gone.text
    async with school.team.db() as db:
        assert {str(each) for each in await db.scalars(select(Lesson.id))} == {everyones, mine}


async def test_three_suggestions_a_day(school: School) -> None:
    async def left() -> int:
        async with school.team.db() as db:
            return await lesson_service.suggestions_left(db, school.team.bot, utcnow())

    first = await school.suggest("One.")
    await school.answer(first, "just-once")
    await school.suggest("Two.")
    assert await left() == 1
    await school.suggest("Three.", to=school.team.sara)
    assert await left() == 0
    async with school.team.db() as db:
        await db.execute(update(Lesson).values(created_at=utcnow() - timedelta(hours=25)))
        await db.commit()
    assert await left() == 3


async def test_everyone_in_the_chat_hears_of_an_answer_but_not_its_words(school: School) -> None:
    lesson = await school.taught()
    async with school.team.db() as db:
        events = list(await db.scalars(select(RunEvent).where(RunEvent.kind == lesson_service.LESSON_UPDATED)))
    assert [event.payload for event in events] == [{"lessonId": lesson, "botId": str(school.team.bot)}]


@pytest.mark.parametrize("path", ["lessons/{id}/answer", "lessons/{id}"])
async def test_nothing_without_signing_in(school: School, path: str) -> None:
    lesson = await school.suggest()
    school.team.client.cookies.clear()
    url = f"{school.org}/{path.format(id=lesson)}"
    method = "POST" if path.endswith("answer") else "DELETE"
    answered = await school.team.client.request(method, url, json={"answer": "remember"})
    assert answered.status_code == 401
