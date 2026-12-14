"""The history opens from the top row and starts empty."""

import pytest
from ui import exact, wait_for, wait_gone

pytestmark = pytest.mark.asyncio(loop_scope="session")


async def test_the_history_opens_and_closes(tester):
    await tester.tap(await tester.find_by_tooltip("History"))
    await wait_for(tester, exact("Nothing downloaded yet."))
    await tester.tap(await tester.find_by_text("Close"))
    await wait_gone(tester, exact("Nothing downloaded yet."))
