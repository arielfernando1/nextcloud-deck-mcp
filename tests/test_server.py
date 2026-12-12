"""Check which tools are registered for each environment flag."""

import asyncio
import importlib
import sys

READ_TOOLS = {
    "list_boards", "get_board", "list_stacks", "get_card", "search_cards", "recent_activity", "list_comments",
}


def _tools(monkeypatch, **env):
    for k in ("NC_DECK_READONLY", "NC_DECK_ALLOW_DELETE"):
        monkeypatch.delenv(k, raising=False)
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    sys.modules.pop("nextcloud_deck_mcp.server", None)
    server = importlib.import_module("nextcloud_deck_mcp.server")
    return {t.name for t in asyncio.run(server.mcp.list_tools())}


def test_default_has_no_delete(monkeypatch):
    tools = _tools(monkeypatch)
    assert READ_TOOLS | {"create_card", "move_card", "create_label", "add_comment"} <= tools
    assert "delete_card" not in tools


def test_read_only(monkeypatch):
    assert _tools(monkeypatch, NC_DECK_READONLY="1", NC_DECK_ALLOW_DELETE="1") == READ_TOOLS


def test_delete_enabled(monkeypatch):
    assert "delete_card" in _tools(monkeypatch, NC_DECK_ALLOW_DELETE="1")
