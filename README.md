# nextcloud-deck-mcp

[Español](README.es.md)

An [MCP](https://modelcontextprotocol.io) (Model Context Protocol) server for [Nextcloud Deck](https://apps.nextcloud.com/apps/deck). It lets an MCP client such as Claude Desktop or Claude Code read and manage your boards, stacks (columns), cards, labels and comments through Deck's REST API.

- 16 tools covering the day-to-day Kanban workflow, plus an opt-in `delete_card`.
- Boards, stacks and labels can be referenced by name or by id. Dates accept `YYYY-MM-DD`.
- Safe by default: a read-only mode, deletion disabled, and credentials that never appear in logs or errors.
- Compact output with short description previews, so large boards do not flood the model's context.

## Requirements

- Python 3.10 or newer.
- A Nextcloud server with the Deck app enabled. It has been used against Nextcloud 34; other versions that serve the Deck REST API v1.0 should work, and reports are welcome.
- An **app password**: Settings > Security > Devices & sessions. Do not use your account password.

## Install

```bash
pip install nextcloud-deck-mcp
```

Or run it without installing, with [uv](https://docs.astral.sh/uv/):

```bash
uvx nextcloud-deck-mcp
```

From source:

```bash
git clone https://github.com/arielfernando1/nextcloud-deck-mcp.git
cd nextcloud-deck-mcp
pip install -e .
```

## Configuration

Everything is configured with environment variables.

| Variable | Required | Description |
|---|---|---|
| `NC_URL` | yes | Nextcloud base URL, e.g. `https://cloud.example.com` or `https://example.com/nextcloud` |
| `NC_USER` | yes | Your Nextcloud user ID (not the e-mail address) |
| `NC_APP_PASSWORD` | yes | The app password |
| `NC_TZ_OFFSET` | no | Time zone for dates, e.g. `-05:00`. Defaults to the local offset of the machine running the server |
| `NC_DECK_READONLY` | no | `1` registers only the read tools |
| `NC_DECK_ALLOW_DELETE` | no | `1` enables `delete_card` (which also requires `confirm=true`) |

If Nextcloud lives in a subdirectory, include it in `NC_URL`.

### Claude Desktop

Add the server to `claude_desktop_config.json` (on Windows `%APPDATA%\Claude\`, on macOS `~/Library/Application Support/Claude/`):

```json
{
  "mcpServers": {
    "nextcloud-deck": {
      "command": "uvx",
      "args": ["nextcloud-deck-mcp"],
      "env": {
        "NC_URL": "https://cloud.example.com",
        "NC_USER": "your-user",
        "NC_APP_PASSWORD": "your-app-password",
        "NC_DECK_READONLY": "1"
      }
    }
  }
}
```

If you installed it with `pip` instead, use `"command": "python"` and `"args": ["-m", "nextcloud_deck_mcp"]`, with the same Python that has the package installed. Restart Claude Desktop completely afterwards. Starting with `NC_DECK_READONLY=1` is recommended: remove it once reading works.

### Claude Code

```bash
claude mcp add nextcloud-deck \
  -e NC_URL=https://cloud.example.com -e NC_USER=your-user \
  -e NC_APP_PASSWORD="$NCPW" -e NC_DECK_READONLY=1 \
  -- uvx nextcloud-deck-mcp
```

## Tools

| Tool | What it does | Kind |
|---|---|---|
| `list_boards` | Your boards, who they are shared with, and whether you can edit them | read |
| `get_board` | Labels, users and owner of a board | read |
| `list_stacks` | Stacks of a board with their cards (short description previews by default) | read |
| `get_card` | One card with its full description | read |
| `search_cards` | Text search in titles and descriptions | read |
| `recent_activity` | Cards modified in the last N days, with created, modified and completed dates | read |
| `list_comments` | Comments of a card | read |
| `create_stack` | Add a stack at the end of a board | write |
| `create_card` | Create a card in a stack, with description and due date | write |
| `update_card` | Change title, description or due date (only what you send) | write |
| `move_card` | Move or reorder a card | write |
| `create_label` | Create a label (does not duplicate an existing one) | write |
| `assign_label` | Assign or remove an existing label | write |
| `assign_user` | Assign or unassign a user | write |
| `archive_card` | Archive a card (reversible from Deck) | write |
| `add_comment` | Comment on a card | write |
| `delete_card` | Permanently delete a card | disabled by default |

Example prompts: "list my boards", "create a card 'Prepare report' in To do on the Work board, due Friday, label High", "what was completed in the last week on Work?".

## Security notes

- Credentials are read from the environment only and are never logged or included in error messages.
- Every request runs with the permissions of the app password's user. Use a dedicated app password per integration so you can revoke it on its own.
- Deletion is off by default and needs both `NC_DECK_ALLOW_DELETE=1` and `confirm=true`. Prefer `archive_card`.
- Card titles, descriptions and comments are third-party text that is passed to the model, and they can contain instructions aimed at it (prompt injection). Do not store secrets or personal data in cards, and be careful with boards shared with people you do not fully trust.
- Archived cards are not returned by Deck's listing endpoints, so they do not appear in `list_stacks`, `search_cards` or `recent_activity`.

## Development

```bash
pip install -e ".[dev]"
pytest
```

The tests run against an in-memory fake Deck and need no network or credentials. CI runs them on Python 3.10 to 3.13.

## Roadmap

Attachments, board creation and sharing, label editing and deletion, structured checklist items, and bulk operations are not implemented yet. Issues and pull requests are welcome.

## License

[MIT](LICENSE)
