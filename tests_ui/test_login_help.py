"""The login help stays out of the way until asked for."""

import pytest
from ui import exact, wait_for, wait_gone

pytestmark = pytest.mark.asyncio(loop_scope="session")


async def test_the_main_screen_has_no_cookie_instructions(tester):
    assert not (await tester.find_by_text_containing("Get cookies.txt LOCALLY")).count


async def test_it_opens_from_advanced_and_closes(tester):
    await tester.tap(await tester.find_by_text("Advanced"))
    await tester.pump_and_settle()
    try:
        await tester.tap(await tester.find_by_tooltip("Login help"))
        await wait_for(tester, exact("Videos that need a login"))
        await tester.tap(await tester.find_by_text("Close"))
        await wait_gone(tester, exact("Videos that need a login"))
    finally:
        await tester.tap(await tester.find_by_text("Advanced"))
        await tester.pump_and_settle()
