"""The clipboard link can be turned off, in Advanced."""

import pytest
from ui import exact, wait_for

pytestmark = pytest.mark.asyncio(loop_scope="session")


async def test_the_switch_is_in_advanced(tester):
    await tester.tap(await tester.find_by_text("Advanced"))
    await tester.pump_and_settle()
    try:
        await wait_for(tester, exact("Paste links from the clipboard"))
    finally:
        await tester.tap(await tester.find_by_text("Advanced"))
        await tester.pump_and_settle()
