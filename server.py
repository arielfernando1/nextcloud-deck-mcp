"""Servidor MCP para Nextcloud Deck.

Variables de entorno:
  NC_URL             https://servidor/nextcloud
  NC_USER            usuario de Nextcloud
  NC_APP_PASSWORD    contrasena de aplicacion (Ajustes > Seguridad)
  NC_TZ_OFFSET       opcional, por defecto -05:00 (Ecuador)
  NC_DECK_READONLY   opcional, "1" registra solo herramientas de lectura
  NC_DECK_ALLOW_DELETE opcional, "1" habilita eliminar_tarjeta
"""

from __future__ import annotations

import os
import sys
from typing import Any

try:  # mcp 2.x
    from mcp.server.mcpserver import MCPServer as _Server
except ImportError:  # mcp 1.x
    from mcp.server.fastmcp import FastMCP as _Server

from deck_client import Config, DeckClient

mcp = _Server("nextcloud-deck")

_client: DeckClient | None = None


def _c() -> DeckClient:
    global _client
    if _client is None:
        _client = DeckClient(Config.from_env())
    return _client


def _flag(nombre: str) -> bool:
    return os.environ.get(nombre, "").strip().lower() in ("1", "true", "yes", "si")


READONLY = _flag("NC_DECK_READONLY")
ALLOW_DELETE = _flag("NC_DECK_ALLOW_DELETE")


def escritura(fn):
    """Registra la herramienta solo si el modo no es de solo lectura."""
    if READONLY:
        return fn
    return mcp.tool()(fn)


# ------------------------------ Lectura ------------------------------


@mcp.tool()
def listar_tableros() -> list[dict[str, Any]]:
    """Lista los tableros de Deck del usuario (id, titulo, con quien se comparte, si puede editar)."""
    return _c().listar_tableros()


@mcp.tool()
def obtener_tablero(tablero: str) -> dict[str, Any]:
    """Detalle de un tablero: etiquetas disponibles, usuarios y propietario.

    tablero: nombre (exacto o parcial) o id numerico.
    """
    return _c().obtener_tablero(tablero)


@mcp.tool()
def listar_columnas(tablero: str, incluir_tarjetas: bool = True) -> list[dict[str, Any]]:
    """Lista las columnas de un tablero. Con incluir_tarjetas=True trae sus tarjetas compactas
    (id, titulo, descripcion, vence, etiquetas, asignados)."""
    return _c().listar_columnas(tablero, incluir_tarjetas)


@mcp.tool()
def buscar_tarjetas(tablero: str, texto: str, limite: int = 25) -> list[dict[str, Any]]:
    """Busca tarjetas por texto en titulo o descripcion dentro de un tablero."""
    return _c().buscar_tarjetas(tablero, texto, limite)


@mcp.tool()
def actividad_reciente(
    tablero: str, dias: int = 7, columna: str | None = None, limite: int = 50
) -> list[dict[str, Any]]:
    """Tarjetas modificadas en los ultimos N dias, de la mas reciente a la mas antigua.

    Sirve para resumenes semanales y para ver que se completo: use columna="Done" para limitar
    a las tarjetas de esa columna. Cada tarjeta trae creada, modificada y completada (si Deck la informa).
    """
    return _c().actividad_reciente(tablero, dias, columna, limite)


@mcp.tool()
def listar_comentarios(tarjeta_id: int, limite: int = 20) -> list[dict[str, Any]]:
    """Comentarios de una tarjeta."""
    return _c().listar_comentarios(tarjeta_id, limite)


# ------------------------------ Escritura ----------------------------


@escritura
def crear_columna(tablero: str, titulo: str) -> dict[str, Any]:
    """Crea una columna (lista) al final del tablero."""
    return _c().crear_columna(tablero, titulo)


@escritura
def crear_tarjeta(
    tablero: str, columna: str, titulo: str, descripcion: str = "", vence: str = ""
) -> dict[str, Any]:
    """Crea una tarjeta al final de una columna.

    columna: nombre o id. vence: YYYY-MM-DD (se toma 23:59 hora local) o ISO 8601; vacio = sin fecha.
    """
    return _c().crear_tarjeta(tablero, columna, titulo, descripcion, vence or None)


@escritura
def actualizar_tarjeta(
    tablero: str,
    tarjeta_id: int,
    titulo: str | None = None,
    descripcion: str | None = None,
    vence: str | None = None,
) -> dict[str, Any]:
    """Modifica solo los campos enviados. Para quitar la fecha envie vence="" (cadena vacia);
    si omite vence, la fecha no cambia."""
    return _c().actualizar_tarjeta(tablero, tarjeta_id, titulo, descripcion, vence)


@escritura
def mover_tarjeta(
    tablero: str, tarjeta_id: int, columna_destino: str, orden: int | None = None
) -> dict[str, Any]:
    """Mueve una tarjeta a otra columna (o reordena). Sin orden, queda al final."""
    return _c().mover_tarjeta(tablero, tarjeta_id, columna_destino, orden)


@escritura
def crear_etiqueta(tablero: str, titulo: str, color: str = "31CC7C") -> dict[str, Any]:
    """Crea una etiqueta en el tablero (no duplica si ya existe).

    color: 6 digitos hexadecimales sin #, por ejemplo E80606.
    """
    return _c().crear_etiqueta(tablero, titulo, color)


@escritura
def asignar_etiqueta(
    tablero: str, tarjeta_id: int, etiqueta: str, quitar: bool = False
) -> dict[str, Any]:
    """Asigna (o quita con quitar=True) una etiqueta existente del tablero, por nombre o id."""
    return _c().asignar_etiqueta(tablero, tarjeta_id, etiqueta, quitar)


@escritura
def asignar_usuario(
    tablero: str, tarjeta_id: int, usuario: str, quitar: bool = False
) -> dict[str, Any]:
    """Asigna (o desasigna con quitar=True) un usuario de Nextcloud (uid) a la tarjeta."""
    return _c().asignar_usuario(tablero, tarjeta_id, usuario, quitar)


@escritura
def archivar_tarjeta(tablero: str, tarjeta_id: int) -> dict[str, Any]:
    """Archiva una tarjeta (reversible desde la interfaz de Deck)."""
    return _c().archivar_tarjeta(tablero, tarjeta_id)


@escritura
def comentar_tarjeta(tarjeta_id: int, mensaje: str) -> dict[str, Any]:
    """Agrega un comentario a una tarjeta."""
    return _c().comentar_tarjeta(tarjeta_id, mensaje)


if ALLOW_DELETE and not READONLY:

    @mcp.tool()
    def eliminar_tarjeta(tablero: str, tarjeta_id: int, confirmar: bool = False) -> dict[str, Any]:
        """ELIMINA una tarjeta. Es destructivo: exige confirmar=True. Prefiera archivar_tarjeta."""
        if not confirmar:
            raise ValueError("Operacion destructiva: repita con confirmar=True si es intencional.")
        return _c().eliminar_tarjeta(tablero, tarjeta_id)


def main() -> None:
    print(
        f"nextcloud-deck-mcp iniciado (solo lectura={READONLY}, eliminar={ALLOW_DELETE and not READONLY})",
        file=sys.stderr,
    )
    mcp.run()  # stdio


if __name__ == "__main__":
    main()
