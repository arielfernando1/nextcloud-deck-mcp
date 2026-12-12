"""Pruebas contra un Deck simulado en memoria (httpx.MockTransport). No toca red."""

import json
import re

import httpx
import pytest

from deck_client import Config, DeckClient, DeckError, normalizar_fecha

BASE = "https://nc.test/nextcloud"


class FakeDeck:
    def __init__(self):
        self.calls = []
        self.boards = [
            {"id": 10, "title": "Actividades", "deletedAt": 0, "archived": False, "acl": [],
             "permissions": {"PERMISSION_EDIT": True},
             "labels": [{"id": 5, "title": "Urgente"}], "users": [], "owner": {"uid": "ariel"}},
            {"id": 11, "title": "Practicas", "deletedAt": 0, "archived": False,
             "acl": [{"participant": {"uid": "Cristian"}}], "permissions": {"PERMISSION_EDIT": True},
             "labels": [], "users": [], "owner": {"uid": "ariel"}},
            {"id": 12, "title": "Practicas viejo", "deletedAt": 99, "archived": False, "acl": [],
             "permissions": {}, "labels": [], "users": [], "owner": {"uid": "ariel"}},
        ]
        self.stacks = {
            10: [
                {"id": 100, "title": "Por hacer", "order": 0, "cards": [
                    {"id": 1000, "title": "Revisar APEX", "description": "modulo PPP", "type": "plain",
                     "owner": {"uid": "ariel"}, "order": 0, "duedate": "2026-12-20T23:59:00-05:00",
                     "labels": [], "assignedUsers": [], "archived": False}]},
                {"id": 101, "title": "Hecho", "order": 1, "cards": []},
            ],
            11: [],
        }
        self.comments = []

    def handler(self, req: httpx.Request) -> httpx.Response:
        self.calls.append((req.method, req.url.path, json.loads(req.content) if req.content else None))
        assert req.headers["OCS-APIREQUEST"] == "true"
        path = req.url.path.replace("/nextcloud/index.php/apps/deck/api/v1.0", "")
        body = json.loads(req.content) if req.content else {}
        m = req.method

        if "/ocs/v2.php/apps/deck/api/v1.0/cards/" in req.url.path:
            if m == "POST":
                msg = {"id": 1, "actorId": "ariel", "message": body["message"]}
                self.comments.append(msg)
                return httpx.Response(200, json={"ocs": {"meta": {}, "data": msg}})
            return httpx.Response(200, json={"ocs": {"meta": {}, "data": self.comments}})

        if (mt := re.fullmatch(r"/boards/(\d+)/labels", path)) and m == "POST":
            b = next(b for b in self.boards if b["id"] == int(mt[1]))
            l = {"id": 90 + len(b["labels"]), **body}
            b["labels"].append(l)
            return httpx.Response(200, json=l)
        if path == "/boards" and m == "GET":
            return httpx.Response(200, json=self.boards)
        if (mt := re.fullmatch(r"/boards/(\d+)", path)) and m == "GET":
            b = next(b for b in self.boards if b["id"] == int(mt[1]))
            return httpx.Response(200, json=b)
        if (mt := re.fullmatch(r"/boards/(\d+)/stacks", path)):
            bid = int(mt[1])
            if m == "GET":
                return httpx.Response(200, json=self.stacks[bid])
            s = {"id": 200 + len(self.stacks[bid]), "title": body["title"], "order": body["order"], "cards": []}
            self.stacks[bid].append(s)
            return httpx.Response(200, json=s)
        if (mt := re.fullmatch(r"/boards/(\d+)/stacks/(\d+)/cards", path)) and m == "POST":
            card = {"id": 2000, "type": "plain", "owner": {"uid": "ariel"}, "labels": [],
                    "assignedUsers": [], "archived": False, **body}
            next(s for s in self.stacks[int(mt[1])] if s["id"] == int(mt[2]))["cards"].append(card)
            return httpx.Response(200, json=card)
        if (mt := re.fullmatch(r"/boards/(\d+)/stacks/(\d+)/cards/(\d+)", path)):
            st = next(s for s in self.stacks[int(mt[1])] if s["id"] == int(mt[2]))
            card = next(c for c in st["cards"] if c["id"] == int(mt[3]))
            if m == "PUT":
                card.update(body)
                return httpx.Response(200, json=card)
            if m == "DELETE":
                st["cards"].remove(card)
                return httpx.Response(200, json=card)
        if (mt := re.fullmatch(r"/boards/(\d+)/stacks/(\d+)/cards/(\d+)/(\w+)", path)) and m == "PUT":
            bid, sid, cid, accion = int(mt[1]), int(mt[2]), int(mt[3]), mt[4]
            origen = next(s for s in self.stacks[bid] if s["id"] == sid)
            card = next(c for c in origen["cards"] if c["id"] == cid)
            if accion == "reorder":
                origen["cards"].remove(card)
                dest = next(s for s in self.stacks[bid] if s["id"] == body["stackId"])
                dest["cards"].insert(body["order"], card)
            elif accion == "assignLabel":
                card["labels"].append({"id": body["labelId"], "title": "Urgente"})
            elif accion == "removeLabel":
                card["labels"] = [l for l in card["labels"] if l["id"] != body["labelId"]]
            elif accion == "assignUser":
                card["assignedUsers"].append({"participant": {"uid": body["userId"]}})
            elif accion == "archive":
                origen["cards"].remove(card)
            return httpx.Response(200, json=card)
        return httpx.Response(404, json={"message": "ruta no simulada " + path})


@pytest.fixture
def fake():
    return FakeDeck()


@pytest.fixture
def cli(fake):
    return DeckClient(Config(BASE, "ariel", "x" * 8), transport=httpx.MockTransport(fake.handler))


def test_listar_tableros_omite_eliminados(cli):
    t = cli.listar_tableros()
    assert [b["id"] for b in t] == [10, 11]
    assert t[1]["compartido_con"] == ["Cristian"]


def test_resolver_tablero_nombre_id_y_errores(cli):
    assert cli.resolver_tablero("actividades") == 10
    assert cli.resolver_tablero("10") == 10
    assert cli.resolver_tablero("Practicas") == 11  # exacto gana sobre parcial
    with pytest.raises(DeckError, match="Opciones"):
        cli.resolver_tablero("inexistente")


def test_listar_columnas_compacto(cli):
    cols = cli.listar_columnas("Actividades")
    assert cols[0]["num_tarjetas"] == 1
    assert cols[0]["tarjetas"][0]["titulo"] == "Revisar APEX"
    assert "owner" not in cols[0]["tarjetas"][0]


def test_crear_tarjeta_con_fecha_local(cli, fake):
    c = cli.crear_tarjeta("Actividades", "hecho", "Nueva", "desc", "2026-12-31")
    assert c["vence"] == "2026-12-31T23:59:00-05:00"
    assert c["columna"] == "Hecho"
    metodo, ruta, cuerpo = fake.calls[-1]
    assert ruta.endswith("/boards/10/stacks/101/cards") and cuerpo["type"] == "plain"


def test_actualizar_preserva_y_quita_fecha(cli):
    c = cli.actualizar_tarjeta("Actividades", 1000, titulo="Revisar APEX 22.1")
    assert c["titulo"] == "Revisar APEX 22.1" and c["vence"] == "2026-12-20T23:59:00-05:00"
    assert c["descripcion"] == "modulo PPP"
    c = cli.actualizar_tarjeta("Actividades", 1000, vence="2026-12-25")
    assert c["vence"] == "2026-12-25T23:59:00-05:00"


def test_mover_tarjeta(cli):
    r = cli.mover_tarjeta("Actividades", 1000, "Hecho")
    assert r["de"] == "Por hacer" and r["a"] == "Hecho"
    cols = {c["titulo"]: c["num_tarjetas"] for c in cli.listar_columnas("Actividades")}
    assert cols == {"Por hacer": 0, "Hecho": 1}


def test_etiquetas_y_usuarios(cli):
    c = cli.asignar_etiqueta("Actividades", 1000, "urgente")
    assert c["etiquetas"] == ["Urgente"]
    c = cli.asignar_etiqueta("Actividades", 1000, "Urgente", quitar=True)
    assert c["etiquetas"] == []
    with pytest.raises(DeckError, match="no existe"):
        cli.asignar_etiqueta("Actividades", 1000, "Nada")
    c = cli.asignar_usuario("Actividades", 1000, "Cristian")
    assert c["asignados"] == ["Cristian"]


def test_buscar_y_archivar(cli):
    assert [t["id"] for t in cli.buscar_tarjetas("Actividades", "ppp")] == [1000]
    r = cli.archivar_tarjeta("Actividades", 1000)
    assert r["archivada"] is True
    assert cli.buscar_tarjetas("Actividades", "ppp") == []


def test_comentarios_ocs(cli):
    assert cli.comentar_tarjeta(1000, "Listo")["mensaje"] == "Listo"
    assert cli.listar_comentarios(1000)[0]["autor"] == "ariel"
    with pytest.raises(DeckError):
        cli.comentar_tarjeta(1000, "  ")


def test_eliminar(cli):
    assert cli.eliminar_tarjeta("Actividades", 1000)["eliminada"] is True


def test_errores_http_sin_filtrar_credenciales():
    def h(req):
        return httpx.Response(401)

    c = DeckClient(Config(BASE, "ariel", "secreto-123"), transport=httpx.MockTransport(h))
    with pytest.raises(DeckError) as e:
        c.listar_tableros()
    assert "401" in str(e.value) and "secreto-123" not in str(e.value)


def test_reintento_ante_5xx():
    n = {"i": 0}

    def h(req):
        n["i"] += 1
        return httpx.Response(502) if n["i"] == 1 else httpx.Response(200, json=[])

    c = DeckClient(Config(BASE, "u", "p"), transport=httpx.MockTransport(h))
    assert c.listar_tableros() == [] and n["i"] == 2


def test_normalizar_fecha():
    assert normalizar_fecha("") is None
    assert normalizar_fecha("2026-12-31") == "2026-12-31T23:59:00-05:00"
    assert normalizar_fecha("2026-12-31T10:00:00") == "2026-12-31T10:00:00-05:00"
    assert normalizar_fecha("2026-12-31T10:00:00Z") == "2026-12-31T10:00:00+00:00"
    with pytest.raises(DeckError):
        normalizar_fecha("manana")


def test_crear_etiqueta_idempotente(cli, fake):
    r = cli.crear_etiqueta("Actividades", "Alta", "#e80606")
    assert r["creada"] is True and r["color"] == "E80606"
    assert cli.crear_etiqueta("Actividades", "alta")["creada"] is False
    assert cli.crear_etiqueta("Actividades", "Urgente")["creada"] is False  # ya existia en el simulado
    with pytest.raises(DeckError, match="Color"):
        cli.crear_etiqueta("Actividades", "Baja", "rojo")
    assert sum(1 for c in fake.calls if c[0] == "POST" and c[1].endswith("/labels")) == 1


def test_actividad_reciente_y_campos_de_fecha(cli, fake):
    from datetime import datetime, timezone, timedelta
    ahora = datetime(2026, 12, 9, 18, 0, tzinfo=timezone(timedelta(hours=-5)))
    cli._ahora = lambda: ahora
    hace2 = int((ahora - timedelta(days=2)).timestamp())
    hace20 = int((ahora - timedelta(days=20)).timestamp())
    fake.stacks[10][0]["cards"][0].update(lastModified=hace2, createdAt=hace20, lastEditor="ariel")
    fake.stacks[10][1]["cards"].append(
        {"id": 3000, "title": "Vieja", "labels": [], "assignedUsers": [], "lastModified": hace20,
         "createdAt": hace20, "done": "2026-11-20T10:00:00+00:00"})
    r = cli.actividad_reciente("Actividades", dias=7)
    assert [c["id"] for c in r] == [1000]
    assert r[0]["columna"] == "Por hacer" and r[0]["editor"] == "ariel"
    assert r[0]["modificada"].endswith("-05:00") and r[0]["creada"] < r[0]["modificada"]
    todo = cli.actividad_reciente("Actividades", dias=30)
    assert {c["id"] for c in todo} == {1000, 3000}
    hecho = next(c for c in todo if c["id"] == 3000)
    assert hecho["completada"] == "2026-11-20T05:00:00-05:00"
    assert [c["id"] for c in cli.actividad_reciente("Actividades", 30, columna="Hecho")] == [3000]
    with pytest.raises(DeckError):
        cli.actividad_reciente("Actividades", dias=0)
