"""Verifica el registro de herramientas segun las banderas de entorno."""

import asyncio
import importlib
import sys


def _tools(monkeypatch, **env):
    for k in ("NC_DECK_READONLY", "NC_DECK_ALLOW_DELETE"):
        monkeypatch.delenv(k, raising=False)
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    sys.modules.pop("server", None)
    srv = importlib.import_module("server")
    return {t.name for t in asyncio.run(srv.mcp.list_tools())}


def test_por_defecto_sin_eliminar(monkeypatch):
    t = _tools(monkeypatch)
    assert {"listar_tableros", "crear_tarjeta", "mover_tarjeta", "comentar_tarjeta"} <= t
    assert "eliminar_tarjeta" not in t


def test_solo_lectura(monkeypatch):
    t = _tools(monkeypatch, NC_DECK_READONLY="1", NC_DECK_ALLOW_DELETE="1")
    assert t == {"listar_tableros", "obtener_tablero", "listar_columnas", "buscar_tarjetas", "listar_comentarios", "actividad_reciente"}


def test_eliminar_habilitado(monkeypatch):
    assert "eliminar_tarjeta" in _tools(monkeypatch, NC_DECK_ALLOW_DELETE="1")
