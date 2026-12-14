"""A preset sets the options; changing one by hand shows which preset that makes."""

import pytest
from ui import exact, wait_for

pytestmark = pytest.mark.asyncio(loop_scope="session")


async def test_music_then_back_to_editing_by_hand(tester):
    await tester.tap(await tester.find_by_text("For editing"))
    await tester.pump_and_settle()
    await tester.tap(await tester.find_by_text("Music"))
    await tester.pump_and_settle()
    await wait_for(tester, exact("Music"))
    # Music only ticked Audio only: unticking it gives For editing's options back.
    await tester.tap(await tester.find_by_text("Audio only"))
    await wait_for(tester, exact("For editing"))
