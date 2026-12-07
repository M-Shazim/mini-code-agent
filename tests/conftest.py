import pytest


@pytest.fixture(autouse=True)
def private_chat_folder(tmp_path, monkeypatch):
    # tests must never write chats into the real ~/.mini_agent
    monkeypatch.setenv("MINI_AGENT_HOME", str(tmp_path / "mini_agent_home"))
