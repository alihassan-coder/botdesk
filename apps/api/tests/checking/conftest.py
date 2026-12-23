"""What several files of these tests share."""

import pytest

from tests.checking.test_check_step import office

__all__ = ["office"]


@pytest.fixture(autouse=True)
def second_opinions() -> None:
    """The real ones: these tests are about them."""
