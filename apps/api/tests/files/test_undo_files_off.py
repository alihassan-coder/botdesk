"""Undo for files is off until it's safe (`Settings.undo_files`): bots save, change and delete files as before."""

from src.plugins.files import changed
from tests.conftest import TEST_SETTINGS
from tests.files.test_undo_files import Desk
from tests.support.bot_at_work import a_bot_at_work


async def test_off_nothing_is_kept_and_nothing_can_be_undone() -> None:
    async with a_bot_at_work("Scout", TEST_SETTINGS.model_copy(update={"undo_files": False})) as work:
        desk = Desk(work)
        await desk.upload("plan.md", b"Ali's plan")
        saved = await desk.save("plan.md", "The bot's plan")
        edited = await work.call("files.edit", path="plan.md", before="bot's", after="team's")
        assert await desk.text("plan.md") == "The team's plan"
        deleted = await work.call("files.delete", path="plan.md")
        assert await desk.text("plan.md") is None
        assert [changed(result) for result in (saved, edited, deleted)] == [[], [], []]  # so no Undo is offered
        assert deleted == {"deleted": "plan.md"} and "before" not in saved
        assert await desk.kept() == 0
