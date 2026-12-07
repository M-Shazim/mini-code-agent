import asyncio

import pytest

pytest.importorskip("textual")

from textual.widgets import Markdown, Static  # noqa: E402

from mini_agent import tui  # noqa: E402
from tests.test_runner import answer, fake  # noqa: E402


def test_tui_chat(tmp_path, monkeypatch):
    llm = fake([answer("Hello from the agent"), answer("Still here.")])
    monkeypatch.setattr(tui.AgentTUI, "llm", lambda self: llm)
    notes = tmp_path / "notes.txt"
    notes.write_text("hi")

    async def run():
        app = tui.AgentTUI()
        app.key, app.workspace = "test", str(tmp_path / "ws")
        async with app.run_test(size=(120, 40)) as pilot:
            app.query_one("#input").value = f"/add {notes}"
            await pilot.press("enter")
            assert app.files == [str(notes.resolve())]
            app.query_one("#input").value = "hi there"
            await pilot.press("enter")
            for _ in range(200):
                await pilot.pause(0.02)
                if not app.busy:
                    break
            assert not app.busy and app.files == []
            replies = [m.source for m in app.query(Markdown)]
            assert "Hello from the agent" in replies
            assert len(app.chat_ids) == 1  # saved and listed in the sidebar
            assert str(notes.resolve()) in llm.seen[0][1]["content"]

    asyncio.run(run())
