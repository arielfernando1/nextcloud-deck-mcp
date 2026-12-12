"""MCP server for Nextcloud Deck.

Environment variables:
  NC_URL                 Nextcloud base URL, e.g. https://cloud.example.com/nextcloud
  NC_USER                Nextcloud user ID (not the e-mail address)
  NC_APP_PASSWORD        App password (Settings > Security)
  NC_TZ_OFFSET           Optional, e.g. -05:00. Defaults to this machine's local offset
  NC_DECK_READONLY       Optional, "1" registers read-only tools only
  NC_DECK_ALLOW_DELETE   Optional, "1" enables delete_card
"""

from __future__ import annotations

import os
import sys
from typing import Any

try:  # mcp 2.x
    from mcp.server.mcpserver import MCPServer as _Server
except ImportError:  # mcp 1.x
    from mcp.server.fastmcp import FastMCP as _Server

from .client import Config, DeckClient

mcp = _Server("nextcloud-deck")

_client: DeckClient | None = None


def _c() -> DeckClient:
    global _client
    if _client is None:
        _client = DeckClient(Config.from_env())
    return _client


def _flag(name: str) -> bool:
    return os.environ.get(name, "").strip().lower() in ("1", "true", "yes")


READONLY = _flag("NC_DECK_READONLY")
ALLOW_DELETE = _flag("NC_DECK_ALLOW_DELETE")


def write_tool(fn):
    """Register the tool only when the server is not in read-only mode."""
    if READONLY:
        return fn
    return mcp.tool()(fn)


# ------------------------------ Read ------------------------------


@mcp.tool()
def list_boards() -> list[dict[str, Any]]:
    """List the user's Deck boards (id, title, who they are shared with, whether the user can edit)."""
    return _c().list_boards()


@mcp.tool()
def get_board(board: str) -> dict[str, Any]:
    """Board details: available labels, users and owner.

    board: name (exact or unique partial match) or numeric id.
    """
    return _c().get_board(board)


@mcp.tool()
def list_stacks(board: str, include_cards: bool = True, full_descriptions: bool = False) -> list[dict[str, Any]]:
    """List the stacks (columns) of a board, optionally with their cards.

    Descriptions are cut to a short preview by default to keep the output small
    (description_truncated=true marks them). Use get_card for one full card, or
    full_descriptions=true for everything.
    """
    return _c().list_stacks(board, include_cards, full_descriptions)


@mcp.tool()
def get_card(board: str, card_id: int) -> dict[str, Any]:
    """One card with its full description, labels, assignees and dates."""
    return _c().get_card(board, card_id)


@mcp.tool()
def search_cards(board: str, text: str, limit: int = 25) -> list[dict[str, Any]]:
    """Search cards by text in the title or description within a board."""
    return _c().search_cards(board, text, limit)


@mcp.tool()
def recent_activity(board: str, days: int = 7, stack: str | None = None, limit: int = 50) -> list[dict[str, Any]]:
    """Cards modified in the last N days, newest first.

    Useful for weekly summaries and to see what was completed: pass stack="Done" to limit it to
    that stack. Each card has created, modified and completed (when Deck reports it). Archived
    cards are not included.
    """
    return _c().recent_activity(board, days, stack, limit)


@mcp.tool()
def list_comments(card_id: int, limit: int = 20) -> list[dict[str, Any]]:
    """Comments of a card."""
    return _c().list_comments(card_id, limit)


# ------------------------------ Write ------------------------------


@write_tool
def create_stack(board: str, title: str) -> dict[str, Any]:
    """Create a stack (column) at the end of the board."""
    return _c().create_stack(board, title)


@write_tool
def create_card(board: str, stack: str, title: str, description: str = "", due: str = "") -> dict[str, Any]:
    """Create a card at the end of a stack.

    stack: name or id. due: YYYY-MM-DD (taken as 23:59 local time) or ISO 8601; empty means no date.
    """
    return _c().create_card(board, stack, title, description, due or None)


@write_tool
def update_card(
    board: str,
    card_id: int,
    title: str | None = None,
    description: str | None = None,
    due: str | None = None,
) -> dict[str, Any]:
    """Change only the fields that are sent. To remove the due date send due="" (empty string);
    if due is omitted the date does not change."""
    return _c().update_card(board, card_id, title, description, due)


@write_tool
def move_card(board: str, card_id: int, target_stack: str, position: int | None = None) -> dict[str, Any]:
    """Move a card to another stack (or reorder it). Without a position it goes to the end."""
    return _c().move_card(board, card_id, target_stack, position)


@write_tool
def create_label(board: str, title: str, color: str = "31CC7C") -> dict[str, Any]:
    """Create a label on the board (it does not duplicate an existing one).

    color: 6 hexadecimal digits without #, e.g. E80606.
    """
    return _c().create_label(board, title, color)


@write_tool
def assign_label(board: str, card_id: int, label: str, remove: bool = False) -> dict[str, Any]:
    """Assign (or remove with remove=true) an existing board label, by name or id."""
    return _c().assign_label(board, card_id, label, remove)


@write_tool
def assign_user(board: str, card_id: int, user: str, remove: bool = False) -> dict[str, Any]:
    """Assign (or unassign with remove=true) a Nextcloud user (uid) to the card."""
    return _c().assign_user(board, card_id, user, remove)


@write_tool
def archive_card(board: str, card_id: int) -> dict[str, Any]:
    """Archive a card (reversible from the Deck interface)."""
    return _c().archive_card(board, card_id)


@write_tool
def add_comment(card_id: int, message: str) -> dict[str, Any]:
    """Add a comment to a card."""
    return _c().add_comment(card_id, message)


if ALLOW_DELETE and not READONLY:

    @mcp.tool()
    def delete_card(board: str, card_id: int, confirm: bool = False) -> dict[str, Any]:
        """PERMANENTLY delete a card. Destructive: requires confirm=true. Prefer archive_card."""
        if not confirm:
            raise ValueError("Destructive operation: call again with confirm=true if this is intended.")
        return _c().delete_card(board, card_id)


def main() -> None:
    print(
        f"nextcloud-deck-mcp started (read-only={READONLY}, delete={ALLOW_DELETE and not READONLY})",
        file=sys.stderr,
    )
    mcp.run()  # stdio


if __name__ == "__main__":
    main()
