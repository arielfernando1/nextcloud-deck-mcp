"""Minimal Nextcloud Deck REST client (API v1.0 plus the OCS comments endpoint).

It knows nothing about MCP: it only speaks HTTP, validates input and compacts the
output. Credentials come from the environment and are never logged or included in
error messages.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

import httpx

DECK_PATH = "/index.php/apps/deck/api/v1.0"
OCS_PATH = "/ocs/v2.php/apps/deck/api/v1.0"
DESCRIPTION_PREVIEW_CHARS = 200

_OFFSET_RE = re.compile(r"[+-]\d{2}:\d{2}")


class DeckError(Exception):
    """A readable error meant for the user or the model."""


def _local_offset() -> str:
    delta = datetime.now().astimezone().utcoffset() or timedelta(0)
    minutes = int(delta.total_seconds() // 60)
    sign = "-" if minutes < 0 else "+"
    h, m = divmod(abs(minutes), 60)
    return f"{sign}{h:02d}:{m:02d}"


def _tz(offset: str) -> timezone:
    if not _OFFSET_RE.fullmatch(offset):
        raise DeckError(f"Invalid NC_TZ_OFFSET '{offset}'. Use the form +HH:MM or -HH:MM.")
    sign = -1 if offset[0] == "-" else 1
    return timezone(sign * timedelta(hours=int(offset[1:3]), minutes=int(offset[4:6])))


@dataclass(frozen=True)
class Config:
    base_url: str
    user: str
    app_password: str
    tz_offset: str = "+00:00"
    timeout: float = 20.0

    @classmethod
    def from_env(cls) -> "Config":
        missing = [k for k in ("NC_URL", "NC_USER", "NC_APP_PASSWORD") if not os.environ.get(k)]
        if missing:
            raise DeckError("Missing environment variables: " + ", ".join(missing))
        cfg = cls(
            base_url=os.environ["NC_URL"].rstrip("/"),
            user=os.environ["NC_USER"],
            app_password=os.environ["NC_APP_PASSWORD"],
            tz_offset=os.environ.get("NC_TZ_OFFSET") or _local_offset(),
        )
        _tz(cfg.tz_offset)  # validate early
        return cfg


_STATUS_MSG = {
    400: "Bad request (400). Check the parameters.",
    401: "Not authenticated (401). Check NC_USER and NC_APP_PASSWORD.",
    403: "Permission denied on this resource (403).",
    404: "Not found (404). Check the identifiers, or whether the Deck app is enabled.",
    409: "Conflict (409). The resource changed; fetch it again.",
    429: "Too many requests (429). Wait a few seconds.",
}


def normalize_date(value: str | None, tz_offset: str = "+00:00") -> str | None:
    """Accept 'YYYY-MM-DD' or ISO 8601 and return ISO 8601 with a zone.

    A bare date means 23:59 of that day in tz_offset. An empty string or None means
    'no date' and returns None.
    """
    if value is None or not value.strip():
        return None
    v = value.strip()
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", v):
        return f"{v}T23:59:00{tz_offset}"
    try:
        dt = datetime.fromisoformat(v.replace("Z", "+00:00"))
    except ValueError as e:
        raise DeckError(f"Invalid date '{value}'. Use YYYY-MM-DD or ISO 8601.") from e
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=_tz(tz_offset))
    return dt.isoformat(timespec="seconds")


def _ts(value: Any, tz_offset: str = "+00:00") -> str | None:
    """Epoch seconds or ISO 8601 to ISO 8601 in the local zone. 0, None or '' give None."""
    if value in (None, "", 0, False):
        return None
    try:
        tz = _tz(tz_offset)
        if isinstance(value, (int, float)) or str(value).isdigit():
            return datetime.fromtimestamp(int(value), tz).isoformat(timespec="seconds")
        return datetime.fromisoformat(str(value).replace("Z", "+00:00")).astimezone(tz).isoformat(
            timespec="seconds"
        )
    except (ValueError, OverflowError, OSError):
        return None


def compact_card(
    c: dict[str, Any],
    stack: str | None = None,
    tz_offset: str = "+00:00",
    description_chars: int | None = DESCRIPTION_PREVIEW_CHARS,
) -> dict[str, Any]:
    """Reduce a Deck card to the fields that matter. description_chars=None keeps it whole."""
    description = c.get("description") or ""
    truncated = description_chars is not None and len(description) > description_chars
    if truncated:
        description = description[:description_chars].rstrip() + "…"
    out: dict[str, Any] = {
        "id": c.get("id"),
        "title": c.get("title"),
        "description": description,
        "due": c.get("duedate"),
        "labels": [e.get("title") for e in c.get("labels") or []],
        "assignees": [(a.get("participant") or {}).get("uid") for a in c.get("assignedUsers") or []],
        "archived": bool(c.get("archived")),
        "created": _ts(c.get("createdAt"), tz_offset),
        "modified": _ts(c.get("lastModified"), tz_offset),
        "completed": _ts(c.get("done"), tz_offset),
    }
    if truncated:
        out["description_truncated"] = True
    if stack is not None:
        out["stack"] = stack
    return out


def _pick(items: list[dict], ref: str | int, kind: str) -> dict:
    """Find an item by id or by (exact, then unique partial) title."""
    text = str(ref).strip()
    if text.isdigit():
        for it in items:
            if it["id"] == int(text):
                return it
    name = text.lower()
    exact = [i for i in items if i["title"].strip().lower() == name]
    if len(exact) == 1:
        return exact[0]
    partial = [] if exact else [i for i in items if name in i["title"].lower()]
    if len(partial) == 1:
        return partial[0]
    options = ", ".join(f"{i['title']} (id {i['id']})" for i in items) or "(none)"
    if len(exact) > 1 or len(partial) > 1:
        raise DeckError(f"{kind} '{ref}' is ambiguous. Options: {options}")
    raise DeckError(f"{kind} '{ref}' not found. Options: {options}")


class DeckClient:
    def __init__(self, config: Config, transport: httpx.BaseTransport | None = None):
        self.config = config
        self._http = httpx.Client(
            auth=(config.user, config.app_password),
            headers={"OCS-APIREQUEST": "true", "Accept": "application/json"},
            timeout=config.timeout,
            transport=transport,
        )

    def close(self) -> None:
        self._http.close()

    def _now(self) -> datetime:
        return datetime.now(_tz(self.config.tz_offset))

    def _compact(
        self, c: dict[str, Any], stack: str | None = None, full: bool = False
    ) -> dict[str, Any]:
        return compact_card(
            c, stack, self.config.tz_offset, None if full else DESCRIPTION_PREVIEW_CHARS
        )

    # ---------- HTTP ----------
    def _request(self, method: str, url: str, json: Any = None) -> Any:
        last: Exception | None = None
        for attempt in (1, 2):
            try:
                r = self._http.request(method, url, json=json)
            except httpx.HTTPError as e:
                last = e
                if attempt == 2:
                    raise DeckError(f"Network error contacting Nextcloud: {type(e).__name__}") from e
                continue
            if r.status_code >= 500 and attempt == 1:
                continue
            if r.status_code >= 400:
                detail = _STATUS_MSG.get(r.status_code, f"HTTP error {r.status_code}.")
                try:
                    body = r.json()
                    msg = body.get("message") if isinstance(body, dict) else None
                    if msg:
                        detail += f" Detail: {msg}"
                except ValueError:
                    pass
                raise DeckError(detail)
            if not r.content:
                return None
            try:
                return r.json()
            except ValueError as e:
                raise DeckError("The server returned a non-JSON response.") from e
        raise DeckError(f"Network error: {last}")  # pragma: no cover

    def _deck(self, method: str, path: str, json: Any = None) -> Any:
        return self._request(method, f"{self.config.base_url}{DECK_PATH}{path}", json)

    def _ocs(self, method: str, path: str, json: Any = None) -> Any:
        data = self._request(method, f"{self.config.base_url}{OCS_PATH}{path}", json)
        if isinstance(data, dict) and "ocs" in data:
            return data["ocs"].get("data")
        return data

    # ---------- Resolution by name ----------
    def resolve_board(self, board: str | int) -> int:
        boards = [b for b in self._deck("GET", "/boards") if not b.get("deletedAt")]
        return _pick(boards, board, "Board")["id"]

    def _stacks(self, board_id: int) -> list[dict]:
        return self._deck("GET", f"/boards/{board_id}/stacks") or []

    def resolve_stack(self, board_id: int, stack: str | int, stacks: list[dict] | None = None) -> dict:
        return _pick(stacks if stacks is not None else self._stacks(board_id), stack, "Stack")

    def locate_card(self, board_id: int, card_id: int) -> tuple[dict, dict]:
        """Return (stack, card). Deck needs the stackId on almost every card route."""
        for s in self._stacks(board_id):
            for c in s.get("cards") or []:
                if c["id"] == card_id:
                    return s, c
        raise DeckError(f"Card {card_id} is not on board {board_id} (or it is archived).")

    def resolve_label(self, board_id: int, label: str | int) -> int:
        labels = self._deck("GET", f"/boards/{board_id}").get("labels") or []
        return _pick(labels, label, "Label")["id"]

    # ---------- Read ----------
    def list_boards(self) -> list[dict]:
        return [
            {
                "id": b["id"],
                "title": b["title"],
                "archived": bool(b.get("archived")),
                "shared_with": [(a.get("participant") or {}).get("uid") for a in b.get("acl") or []],
                "can_edit": (b.get("permissions") or {}).get("PERMISSION_EDIT", False),
            }
            for b in self._deck("GET", "/boards")
            if not b.get("deletedAt")
        ]

    def get_board(self, board: str | int) -> dict:
        b = self._deck("GET", f"/boards/{self.resolve_board(board)}")
        return {
            "id": b["id"],
            "title": b["title"],
            "labels": [{"id": l["id"], "title": l["title"]} for l in b.get("labels") or []],
            "users": [u.get("uid") for u in b.get("users") or []],
            "owner": (b.get("owner") or {}).get("uid"),
        }

    def list_stacks(
        self, board: str | int, include_cards: bool = True, full_descriptions: bool = False
    ) -> list[dict]:
        bid = self.resolve_board(board)
        result = []
        for s in self._stacks(bid):
            cards = s.get("cards") or []
            item: dict[str, Any] = {
                "id": s["id"],
                "title": s["title"],
                "order": s.get("order"),
                "card_count": len(cards),
            }
            if include_cards:
                item["cards"] = [self._compact(c, full=full_descriptions) for c in cards]
            result.append(item)
        return result

    def get_card(self, board: str | int, card_id: int) -> dict:
        bid = self.resolve_board(board)
        st, c = self.locate_card(bid, card_id)
        return self._compact(c, st["title"], full=True)

    def search_cards(self, board: str | int, text: str, limit: int = 25) -> list[dict]:
        bid = self.resolve_board(board)
        q = text.strip().lower()
        if not q:
            raise DeckError("The search text is empty.")
        out = []
        for s in self._stacks(bid):
            for c in s.get("cards") or []:
                if q in (c.get("title") or "").lower() or q in (c.get("description") or "").lower():
                    out.append(self._compact(c, s["title"]))
                    if len(out) >= limit:
                        return out
        return out

    def recent_activity(
        self, board: str | int, days: int = 7, stack: str | int | None = None, limit: int = 50
    ) -> list[dict]:
        """Cards modified in the last N days, newest first (archived cards are not included)."""
        if days < 1:
            raise DeckError("days must be 1 or more.")
        bid = self.resolve_board(board)
        since = self._now() - timedelta(days=days)
        stacks = self._stacks(bid)
        if stack is not None:
            wanted = self.resolve_stack(bid, stack, stacks)["id"]
            stacks = [s for s in stacks if s["id"] == wanted]
        out = []
        for st in stacks:
            for c in st.get("cards") or []:
                item = self._compact(c, st["title"])
                if item["modified"] and datetime.fromisoformat(item["modified"]) >= since:
                    item["editor"] = c.get("lastEditor")
                    out.append(item)
        out.sort(key=lambda x: x["modified"], reverse=True)
        return out[:limit]

    def list_comments(self, card_id: int, limit: int = 20) -> list[dict]:
        data = self._ocs("GET", f"/cards/{card_id}/comments") or []
        return [
            {
                "id": m.get("id"),
                "author": m.get("actorId"),
                "date": m.get("creationDateTime"),
                "message": m.get("message"),
            }
            for m in data[:limit]
        ]

    # ---------- Write ----------
    def create_stack(self, board: str | int, title: str, order: int | None = None) -> dict:
        bid = self.resolve_board(board)
        if order is None:
            order = len(self._stacks(bid))
        s = self._deck("POST", f"/boards/{bid}/stacks", {"title": title, "order": order})
        return {"id": s["id"], "title": s["title"], "order": s.get("order")}

    def create_card(
        self,
        board: str | int,
        stack: str | int,
        title: str,
        description: str = "",
        due: str | None = None,
    ) -> dict:
        bid = self.resolve_board(board)
        st = self.resolve_stack(bid, stack)
        body: dict[str, Any] = {
            "title": title,
            "type": "plain",
            "order": len(st.get("cards") or []),
            "description": description,
        }
        when = normalize_date(due, self.config.tz_offset)
        if when:
            body["duedate"] = when
        c = self._deck("POST", f"/boards/{bid}/stacks/{st['id']}/cards", body)
        return self._compact(c, st["title"])

    def update_card(
        self,
        board: str | int,
        card_id: int,
        title: str | None = None,
        description: str | None = None,
        due: str | None = None,
    ) -> dict:
        """Change only what is sent. due="" removes the date; due=None leaves it as is."""
        bid = self.resolve_board(board)
        st, current = self.locate_card(bid, card_id)
        owner = current.get("owner")
        if isinstance(owner, dict):
            owner = owner.get("uid") or owner.get("primaryKey")
        body: dict[str, Any] = {
            "title": title if title is not None else current["title"],
            "description": description if description is not None else current.get("description") or "",
            "type": current.get("type") or "plain",
            "owner": owner or self.config.user,
            "order": current.get("order", 0),
        }
        if due is None:
            if current.get("duedate"):
                body["duedate"] = current["duedate"]
        else:
            when = normalize_date(due, self.config.tz_offset)
            if when:
                body["duedate"] = when
        c = self._deck("PUT", f"/boards/{bid}/stacks/{st['id']}/cards/{card_id}", body)
        return self._compact(c, st["title"])

    def move_card(
        self, board: str | int, card_id: int, target_stack: str | int, position: int | None = None
    ) -> dict:
        bid = self.resolve_board(board)
        source, _ = self.locate_card(bid, card_id)
        target = self.resolve_stack(bid, target_stack)
        if position is None:
            position = len(target.get("cards") or [])
        self._deck(
            "PUT",
            f"/boards/{bid}/stacks/{source['id']}/cards/{card_id}/reorder",
            {"stackId": target["id"], "order": position},
        )
        return {"card_id": card_id, "from": source["title"], "to": target["title"], "position": position}

    def create_label(self, board: str | int, title: str, color: str = "31CC7C") -> dict:
        """Create a label. If one with the same title exists, return it instead of duplicating."""
        bid = self.resolve_board(board)
        title = title.strip()
        if not title:
            raise DeckError("The label title is empty.")
        color = color.strip().lstrip("#").upper()
        if not re.fullmatch(r"[0-9A-F]{6}", color):
            raise DeckError("Invalid color. Use 6 hexadecimal digits, for example E80606.")
        for existing in self._deck("GET", f"/boards/{bid}").get("labels") or []:
            if existing["title"].strip().lower() == title.lower():
                return {"id": existing["id"], "title": existing["title"], "created": False}
        created = self._deck("POST", f"/boards/{bid}/labels", {"title": title, "color": color})
        return {"id": created["id"], "title": created["title"], "color": created.get("color"), "created": True}

    def _card_action(self, board: str | int, card_id: int, action: str, body: dict | None = None) -> dict:
        bid = self.resolve_board(board)
        st, _ = self.locate_card(bid, card_id)
        self._deck("PUT", f"/boards/{bid}/stacks/{st['id']}/cards/{card_id}/{action}", body)
        _, c = self.locate_card(bid, card_id)
        return self._compact(c, st["title"])

    def assign_label(self, board: str | int, card_id: int, label: str | int, remove: bool = False) -> dict:
        bid = self.resolve_board(board)
        label_id = self.resolve_label(bid, label)
        return self._card_action(bid, card_id, "removeLabel" if remove else "assignLabel", {"labelId": label_id})

    def assign_user(self, board: str | int, card_id: int, user: str, remove: bool = False) -> dict:
        return self._card_action(board, card_id, "unassignUser" if remove else "assignUser", {"userId": user})

    def archive_card(self, board: str | int, card_id: int) -> dict:
        bid = self.resolve_board(board)
        st, c = self.locate_card(bid, card_id)
        self._deck("PUT", f"/boards/{bid}/stacks/{st['id']}/cards/{card_id}/archive")
        return {"archived": True, "id": card_id, "title": c.get("title"), "stack": st["title"]}

    def delete_card(self, board: str | int, card_id: int) -> dict:
        bid = self.resolve_board(board)
        st, c = self.locate_card(bid, card_id)
        self._deck("DELETE", f"/boards/{bid}/stacks/{st['id']}/cards/{card_id}")
        return {"deleted": True, "id": card_id, "title": c.get("title")}

    def add_comment(self, card_id: int, message: str) -> dict:
        if not message.strip():
            raise DeckError("The comment is empty.")
        m = self._ocs("POST", f"/cards/{card_id}/comments", {"message": message}) or {}
        return {"id": m.get("id"), "author": m.get("actorId"), "message": m.get("message")}
