"""Tests against an in-memory fake Deck (httpx.MockTransport). No network access."""

import json
import re
from datetime import datetime, timedelta, timezone

import httpx
import pytest

from nextcloud_deck_mcp.client import Config, DeckClient, DeckError, normalize_date

BASE = "https://nc.test/nextcloud"
TZ = "-05:00"


class FakeDeck:
    def __init__(self):
        self.calls = []
        self.boards = [
            {"id": 10, "title": "Work", "deletedAt": 0, "archived": False, "acl": [],
             "permissions": {"PERMISSION_EDIT": True},
             "labels": [{"id": 5, "title": "Urgent"}], "users": [], "owner": {"uid": "ana"}},
            {"id": 11, "title": "Practice", "deletedAt": 0, "archived": False,
             "acl": [{"participant": {"uid": "bob"}}], "permissions": {"PERMISSION_EDIT": True},
             "labels": [], "users": [], "owner": {"uid": "ana"}},
            {"id": 12, "title": "Practice old", "deletedAt": 99, "archived": False, "acl": [],
             "permissions": {}, "labels": [], "users": [], "owner": {"uid": "ana"}},
        ]
        self.stacks = {
            10: [
                {"id": 100, "title": "To do", "order": 0, "cards": [
                    {"id": 1000, "title": "Review module", "description": "x" * 500, "type": "plain",
                     "owner": {"uid": "ana"}, "order": 0, "duedate": "2026-12-20T23:59:00-05:00",
                     "labels": [], "assignedUsers": [], "archived": False}]},
                {"id": 101, "title": "Done", "order": 1, "cards": []},
            ],
            11: [],
        }
        self.comments = []

    def handler(self, req: httpx.Request) -> httpx.Response:
        body = json.loads(req.content) if req.content else {}
        self.calls.append((req.method, req.url.path, body or None))
        assert req.headers["OCS-APIREQUEST"] == "true"
        path = req.url.path.replace("/nextcloud/index.php/apps/deck/api/v1.0", "")
        m = req.method

        if "/ocs/v2.php/apps/deck/api/v1.0/cards/" in req.url.path:
            if m == "POST":
                msg = {"id": 1, "actorId": "ana", "message": body["message"]}
                self.comments.append(msg)
                return httpx.Response(200, json={"ocs": {"meta": {}, "data": msg}})
            return httpx.Response(200, json={"ocs": {"meta": {}, "data": self.comments}})

        if (mt := re.fullmatch(r"/boards/(\d+)/labels", path)) and m == "POST":
            b = next(b for b in self.boards if b["id"] == int(mt[1]))
            label = {"id": 90 + len(b["labels"]), **body}
            b["labels"].append(label)
            return httpx.Response(200, json=label)
        if path == "/boards" and m == "GET":
            return httpx.Response(200, json=self.boards)
        if (mt := re.fullmatch(r"/boards/(\d+)", path)) and m == "GET":
            return httpx.Response(200, json=next(b for b in self.boards if b["id"] == int(mt[1])))
        if mt := re.fullmatch(r"/boards/(\d+)/stacks", path):
            bid = int(mt[1])
            if m == "GET":
                return httpx.Response(200, json=self.stacks[bid])
            s = {"id": 200 + len(self.stacks[bid]), "title": body["title"], "order": body["order"], "cards": []}
            self.stacks[bid].append(s)
            return httpx.Response(200, json=s)
        if (mt := re.fullmatch(r"/boards/(\d+)/stacks/(\d+)/cards", path)) and m == "POST":
            card = {"id": 2000, "type": "plain", "owner": {"uid": "ana"}, "labels": [],
                    "assignedUsers": [], "archived": False, **body}
            next(s for s in self.stacks[int(mt[1])] if s["id"] == int(mt[2]))["cards"].append(card)
            return httpx.Response(200, json=card)
        if mt := re.fullmatch(r"/boards/(\d+)/stacks/(\d+)/cards/(\d+)", path):
            st = next(s for s in self.stacks[int(mt[1])] if s["id"] == int(mt[2]))
            card = next(c for c in st["cards"] if c["id"] == int(mt[3]))
            if m == "PUT":
                card.update(body)
                return httpx.Response(200, json=card)
            if m == "DELETE":
                st["cards"].remove(card)
                return httpx.Response(200, json=card)
        if (mt := re.fullmatch(r"/boards/(\d+)/stacks/(\d+)/cards/(\d+)/(\w+)", path)) and m == "PUT":
            bid, sid, cid, action = int(mt[1]), int(mt[2]), int(mt[3]), mt[4]
            source = next(s for s in self.stacks[bid] if s["id"] == sid)
            card = next(c for c in source["cards"] if c["id"] == cid)
            if action == "reorder":
                source["cards"].remove(card)
                dest = next(s for s in self.stacks[bid] if s["id"] == body["stackId"])
                dest["cards"].insert(body["order"], card)
            elif action == "assignLabel":
                card["labels"].append({"id": body["labelId"], "title": "Urgent"})
            elif action == "removeLabel":
                card["labels"] = [l for l in card["labels"] if l["id"] != body["labelId"]]
            elif action == "assignUser":
                card["assignedUsers"].append({"participant": {"uid": body["userId"]}})
            elif action == "archive":
                source["cards"].remove(card)
            return httpx.Response(200, json=card)
        return httpx.Response(404, json={"message": "route not simulated " + path})


@pytest.fixture
def fake():
    return FakeDeck()


@pytest.fixture
def cli(fake):
    return DeckClient(Config(BASE, "ana", "x" * 8, tz_offset=TZ), transport=httpx.MockTransport(fake.handler))


def test_list_boards_skips_deleted(cli):
    boards = cli.list_boards()
    assert [b["id"] for b in boards] == [10, 11]
    assert boards[1]["shared_with"] == ["bob"]


def test_resolve_board_by_name_id_and_errors(cli):
    assert cli.resolve_board("work") == 10
    assert cli.resolve_board("10") == 10
    assert cli.resolve_board("Practice") == 11  # exact match wins over partial
    with pytest.raises(DeckError, match="not found"):
        cli.resolve_board("missing")


def test_ambiguous_partial_match_is_rejected(cli, fake):
    fake.boards.append({**fake.boards[0], "id": 13, "title": "Workshop"})
    assert cli.resolve_board("Work") == 10  # exact still wins
    with pytest.raises(DeckError, match="ambiguous"):
        cli.resolve_board("Wor")


def test_list_stacks_truncates_descriptions_by_default(cli):
    stacks = cli.list_stacks("Work")
    card = stacks[0]["cards"][0]
    assert stacks[0]["card_count"] == 1 and card["description_truncated"] is True
    assert len(card["description"]) < 300
    full = cli.list_stacks("Work", full_descriptions=True)[0]["cards"][0]
    assert len(full["description"]) == 500 and "description_truncated" not in full
    assert "cards" not in cli.list_stacks("Work", include_cards=False)[0]


def test_get_card_returns_full_description(cli):
    card = cli.get_card("Work", 1000)
    assert len(card["description"]) == 500 and card["stack"] == "To do"
    with pytest.raises(DeckError, match="not on board"):
        cli.get_card("Work", 9999)


def test_create_card_with_local_due_date(cli, fake):
    c = cli.create_card("Work", "done", "New", "desc", "2026-12-31")
    assert c["due"] == "2026-12-31T23:59:00-05:00" and c["stack"] == "Done"
    method, path, body = fake.calls[-1]
    assert path.endswith("/boards/10/stacks/101/cards") and body["type"] == "plain"


def test_update_card_keeps_and_changes_due(cli):
    c = cli.update_card("Work", 1000, title="Review module 2")
    assert c["title"] == "Review module 2" and c["due"] == "2026-12-20T23:59:00-05:00"
    assert cli.update_card("Work", 1000, due="2026-12-25")["due"] == "2026-12-25T23:59:00-05:00"


def test_move_card(cli):
    r = cli.move_card("Work", 1000, "Done")
    assert r["from"] == "To do" and r["to"] == "Done"
    counts = {s["title"]: s["card_count"] for s in cli.list_stacks("Work")}
    assert counts == {"To do": 0, "Done": 1}


def test_labels_and_users(cli):
    assert cli.assign_label("Work", 1000, "urgent")["labels"] == ["Urgent"]
    assert cli.assign_label("Work", 1000, "Urgent", remove=True)["labels"] == []
    with pytest.raises(DeckError, match="not found"):
        cli.assign_label("Work", 1000, "Nothing")
    assert cli.assign_user("Work", 1000, "bob")["assignees"] == ["bob"]


def test_search_and_archive(cli):
    assert [c["id"] for c in cli.search_cards("Work", "REVIEW")] == [1000]
    assert cli.archive_card("Work", 1000)["archived"] is True
    assert cli.search_cards("Work", "review") == []
    with pytest.raises(DeckError):
        cli.search_cards("Work", "  ")


def test_comments_via_ocs(cli):
    assert cli.add_comment(1000, "Done")["message"] == "Done"
    assert cli.list_comments(1000)[0]["author"] == "ana"
    with pytest.raises(DeckError):
        cli.add_comment(1000, "  ")


def test_delete_card(cli):
    assert cli.delete_card("Work", 1000)["deleted"] is True


def test_create_label_is_idempotent(cli, fake):
    r = cli.create_label("Work", "High", "#e80606")
    assert r["created"] is True and r["color"] == "E80606"
    assert cli.create_label("Work", "high")["created"] is False
    assert cli.create_label("Work", "Urgent")["created"] is False
    with pytest.raises(DeckError, match="color"):
        cli.create_label("Work", "Low", "red")
    assert sum(1 for c in fake.calls if c[0] == "POST" and c[1].endswith("/labels")) == 1


def test_recent_activity_and_date_fields(cli, fake):
    now = datetime(2026, 12, 9, 18, 0, tzinfo=timezone(timedelta(hours=-5)))
    cli._now = lambda: now
    two_days = int((now - timedelta(days=2)).timestamp())
    twenty_days = int((now - timedelta(days=20)).timestamp())
    fake.stacks[10][0]["cards"][0].update(lastModified=two_days, createdAt=twenty_days, lastEditor="ana")
    fake.stacks[10][1]["cards"].append(
        {"id": 3000, "title": "Old", "labels": [], "assignedUsers": [], "lastModified": twenty_days,
         "createdAt": twenty_days, "done": "2026-11-20T10:00:00+00:00"})
    recent = cli.recent_activity("Work", days=7)
    assert [c["id"] for c in recent] == [1000]
    assert recent[0]["stack"] == "To do" and recent[0]["editor"] == "ana"
    assert recent[0]["modified"].endswith("-05:00") and recent[0]["created"] < recent[0]["modified"]
    everything = cli.recent_activity("Work", days=30)
    assert {c["id"] for c in everything} == {1000, 3000}
    done = next(c for c in everything if c["id"] == 3000)
    assert done["completed"] == "2026-11-20T05:00:00-05:00"
    assert [c["id"] for c in cli.recent_activity("Work", 30, stack="Done")] == [3000]
    with pytest.raises(DeckError):
        cli.recent_activity("Work", days=0)


def test_http_errors_do_not_leak_credentials():
    def handler(req):
        return httpx.Response(401)

    c = DeckClient(Config(BASE, "ana", "secret-123"), transport=httpx.MockTransport(handler))
    with pytest.raises(DeckError) as e:
        c.list_boards()
    assert "401" in str(e.value) and "secret-123" not in str(e.value)


def test_retry_on_5xx():
    calls = {"n": 0}

    def handler(req):
        calls["n"] += 1
        return httpx.Response(502) if calls["n"] == 1 else httpx.Response(200, json=[])

    c = DeckClient(Config(BASE, "u", "p"), transport=httpx.MockTransport(handler))
    assert c.list_boards() == [] and calls["n"] == 2


def test_normalize_date():
    assert normalize_date("") is None and normalize_date(None) is None
    assert normalize_date("2026-12-31", TZ) == "2026-12-31T23:59:00-05:00"
    assert normalize_date("2026-12-31T10:00:00", TZ) == "2026-12-31T10:00:00-05:00"
    assert normalize_date("2026-12-31T10:00:00Z", TZ) == "2026-12-31T10:00:00+00:00"
    with pytest.raises(DeckError):
        normalize_date("tomorrow")


def test_config_from_env(monkeypatch):
    for k in ("NC_URL", "NC_USER", "NC_APP_PASSWORD", "NC_TZ_OFFSET"):
        monkeypatch.delenv(k, raising=False)
    with pytest.raises(DeckError, match="NC_URL"):
        Config.from_env()
    monkeypatch.setenv("NC_URL", "https://x/nextcloud/")
    monkeypatch.setenv("NC_USER", "u")
    monkeypatch.setenv("NC_APP_PASSWORD", "p")
    monkeypatch.setenv("NC_TZ_OFFSET", "-05:00")
    cfg = Config.from_env()
    assert cfg.base_url == "https://x/nextcloud" and cfg.tz_offset == "-05:00"
    monkeypatch.setenv("NC_TZ_OFFSET", "UTC-5")
    with pytest.raises(DeckError, match="NC_TZ_OFFSET"):
        Config.from_env()
    monkeypatch.delenv("NC_TZ_OFFSET")
    assert len(Config.from_env().tz_offset) == 6  # falls back to the local offset
