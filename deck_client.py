"""Cliente REST minimo para Nextcloud Deck (API v1.0 y OCS de comentarios).

No conoce MCP: solo habla HTTP, valida y compacta datos. Las credenciales se
leen del entorno y nunca se registran en logs ni en mensajes de error.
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


class DeckError(Exception):
    """Error legible para el usuario o el modelo."""


@dataclass(frozen=True)
class Config:
    base_url: str
    user: str
    app_password: str
    tz_offset: str = "-05:00"
    timeout: float = 20.0

    @classmethod
    def from_env(cls) -> "Config":
        faltan = [k for k in ("NC_URL", "NC_USER", "NC_APP_PASSWORD") if not os.environ.get(k)]
        if faltan:
            raise DeckError("Faltan variables de entorno: " + ", ".join(faltan))
        return cls(
            base_url=os.environ["NC_URL"].rstrip("/"),
            user=os.environ["NC_USER"],
            app_password=os.environ["NC_APP_PASSWORD"],
            tz_offset=os.environ.get("NC_TZ_OFFSET", "-05:00"),
        )


_STATUS_MSG = {
    400: "Solicitud invalida (400). Revise los parametros.",
    401: "No autenticado (401). Revise NC_USER y NC_APP_PASSWORD.",
    403: "Sin permisos sobre este recurso (403).",
    404: "No encontrado (404). Revise los identificadores o si Deck esta habilitado.",
    409: "Conflicto (409). El recurso cambio, vuelva a consultarlo.",
    429: "Demasiadas solicitudes (429). Espere unos segundos.",
}


def normalizar_fecha(valor: str | None, tz_offset: str = "-05:00") -> str | None:
    """Acepta 'YYYY-MM-DD' o ISO 8601 y devuelve ISO 8601 con zona.

    Una fecha sola se interpreta como las 23:59 de ese dia en tz_offset.
    Cadena vacia significa 'quitar la fecha' y devuelve None.
    """
    if valor is None or not valor.strip():
        return None
    v = valor.strip()
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", v):
        return f"{v}T23:59:00{tz_offset}"
    try:
        dt = datetime.fromisoformat(v.replace("Z", "+00:00"))
    except ValueError as e:
        raise DeckError(f"Fecha invalida '{valor}'. Use YYYY-MM-DD o ISO 8601.") from e
    if dt.tzinfo is None:
        h, m = int(tz_offset[1:3]), int(tz_offset[4:6])
        sign = -1 if tz_offset[0] == "-" else 1
        dt = dt.replace(tzinfo=timezone(sign * timedelta(hours=h, minutes=m)))
    return dt.isoformat(timespec="seconds")


def _tz(tz_offset: str) -> timezone:
    sign = -1 if tz_offset[0] == "-" else 1
    return timezone(sign * timedelta(hours=int(tz_offset[1:3]), minutes=int(tz_offset[4:6])))


def _ts(valor: Any, tz_offset: str = "-05:00") -> str | None:
    """Convierte epoch (segundos) o ISO 8601 a ISO 8601 en la zona local. 0, None o vacio dan None."""
    if valor in (None, "", 0, False):
        return None
    try:
        if isinstance(valor, (int, float)) or str(valor).isdigit():
            return datetime.fromtimestamp(int(valor), _tz(tz_offset)).isoformat(timespec="seconds")
        return datetime.fromisoformat(str(valor).replace("Z", "+00:00")).astimezone(_tz(tz_offset)).isoformat(timespec="seconds")
    except (ValueError, OverflowError, OSError):
        return None


def compactar_tarjeta(
    c: dict[str, Any], columna: str | None = None, tz_offset: str = "-05:00"
) -> dict[str, Any]:
    out: dict[str, Any] = {
        "id": c.get("id"),
        "titulo": c.get("title"),
        "descripcion": c.get("description") or "",
        "vence": c.get("duedate"),
        "etiquetas": [e.get("title") for e in c.get("labels") or []],
        "asignados": [
            (a.get("participant") or {}).get("uid") for a in c.get("assignedUsers") or []
        ],
        "archivada": bool(c.get("archived")),
        "creada": _ts(c.get("createdAt"), tz_offset),
        "modificada": _ts(c.get("lastModified"), tz_offset),
        "completada": _ts(c.get("done"), tz_offset),
    }
    if columna is not None:
        out["columna"] = columna
    return out


class DeckClient:
    def __init__(self, config: Config, transport: httpx.BaseTransport | None = None):
        self.config = config
        self._http = httpx.Client(
            auth=(config.user, config.app_password),
            headers={"OCS-APIREQUEST": "true", "Accept": "application/json"},
            timeout=config.timeout,
            transport=transport,
        )

    def _compactar(self, c: dict[str, Any], columna: str | None = None) -> dict[str, Any]:
        return compactar_tarjeta(c, columna, self.config.tz_offset)

    def _ahora(self) -> datetime:
        return datetime.now(_tz(self.config.tz_offset))

    def close(self) -> None:
        self._http.close()

    # ---------- HTTP ----------
    def _request(self, method: str, url: str, json: Any = None, params: dict | None = None) -> Any:
        ultimo: Exception | None = None
        for intento in (1, 2):
            try:
                r = self._http.request(method, url, json=json, params=params)
            except httpx.HTTPError as e:
                ultimo = e
                if intento == 2:
                    raise DeckError(f"Error de red al contactar Nextcloud: {type(e).__name__}") from e
                continue
            if r.status_code >= 500 and intento == 1:
                continue
            if r.status_code >= 400:
                detalle = _STATUS_MSG.get(r.status_code, f"Error HTTP {r.status_code}.")
                try:
                    cuerpo = r.json()
                    msg = cuerpo.get("message") if isinstance(cuerpo, dict) else None
                    if msg:
                        detalle += f" Detalle: {msg}"
                except ValueError:
                    pass
                raise DeckError(detalle)
            if not r.content:
                return None
            try:
                return r.json()
            except ValueError as e:
                raise DeckError("Respuesta no JSON del servidor.") from e
        raise DeckError(f"Error de red: {ultimo}")  # pragma: no cover

    def _deck(self, method: str, path: str, json: Any = None, params: dict | None = None) -> Any:
        return self._request(method, f"{self.config.base_url}{DECK_PATH}{path}", json, params)

    def _ocs(self, method: str, path: str, json: Any = None) -> Any:
        data = self._request(method, f"{self.config.base_url}{OCS_PATH}{path}", json)
        if isinstance(data, dict) and "ocs" in data:
            return data["ocs"].get("data")
        return data

    # ---------- Resolucion por nombre ----------
    def resolver_tablero(self, tablero: str | int) -> int:
        boards = self._deck("GET", "/boards")
        activos = [b for b in boards if not b.get("deletedAt")]
        if isinstance(tablero, int) or str(tablero).isdigit():
            tid = int(tablero)
            if any(b["id"] == tid for b in activos):
                return tid
        nombre = str(tablero).strip().lower()
        exactos = [b for b in activos if b["title"].strip().lower() == nombre]
        if len(exactos) == 1:
            return exactos[0]["id"]
        parciales = [b for b in activos if nombre in b["title"].lower()]
        if len(exactos) == 0 and len(parciales) == 1:
            return parciales[0]["id"]
        opciones = ", ".join(f"{b['title']} (id {b['id']})" for b in activos)
        if exactos or parciales:
            raise DeckError(f"Tablero '{tablero}' es ambiguo. Opciones: {opciones}")
        raise DeckError(f"No existe el tablero '{tablero}'. Opciones: {opciones}")

    def _stacks(self, board_id: int) -> list[dict]:
        return self._deck("GET", f"/boards/{board_id}/stacks") or []

    def resolver_columna(self, board_id: int, columna: str | int) -> dict:
        stacks = self._stacks(board_id)
        if isinstance(columna, int) or str(columna).isdigit():
            for s in stacks:
                if s["id"] == int(columna):
                    return s
        nombre = str(columna).strip().lower()
        exactos = [s for s in stacks if s["title"].strip().lower() == nombre]
        if len(exactos) == 1:
            return exactos[0]
        parciales = [s for s in stacks if nombre in s["title"].lower()]
        if not exactos and len(parciales) == 1:
            return parciales[0]
        opciones = ", ".join(f"{s['title']} (id {s['id']})" for s in stacks)
        raise DeckError(f"Columna '{columna}' no encontrada o ambigua. Opciones: {opciones}")

    def localizar_tarjeta(self, board_id: int, card_id: int) -> tuple[dict, dict]:
        """Devuelve (columna, tarjeta). Deck exige el stackId en casi todas las rutas."""
        for s in self._stacks(board_id):
            for c in s.get("cards") or []:
                if c["id"] == card_id:
                    return s, c
        raise DeckError(f"La tarjeta {card_id} no esta en el tablero {board_id} (o esta archivada).")

    def resolver_etiqueta(self, board_id: int, etiqueta: str | int) -> int:
        board = self._deck("GET", f"/boards/{board_id}")
        labels = board.get("labels") or []
        if isinstance(etiqueta, int) or str(etiqueta).isdigit():
            if any(l["id"] == int(etiqueta) for l in labels):
                return int(etiqueta)
        nombre = str(etiqueta).strip().lower()
        for l in labels:
            if l["title"].strip().lower() == nombre:
                return l["id"]
        opciones = ", ".join(l["title"] for l in labels) or "(el tablero no tiene etiquetas)"
        raise DeckError(f"Etiqueta '{etiqueta}' no existe. Opciones: {opciones}")

    def crear_etiqueta(self, tablero: str | int, titulo: str, color: str = "31CC7C") -> dict:
        """Crea una etiqueta en el tablero. Si ya existe una con ese nombre, no duplica."""
        bid = self.resolver_tablero(tablero)
        titulo = titulo.strip()
        if not titulo:
            raise DeckError("El nombre de la etiqueta esta vacio.")
        color = color.strip().lstrip("#").upper()
        if not re.fullmatch(r"[0-9A-F]{6}", color):
            raise DeckError("Color invalido. Use 6 digitos hexadecimales, por ejemplo E80606.")
        board = self._deck("GET", f"/boards/{bid}")
        for l in board.get("labels") or []:
            if l["title"].strip().lower() == titulo.lower():
                return {"id": l["id"], "titulo": l["title"], "creada": False}
        l = self._deck("POST", f"/boards/{bid}/labels", {"title": titulo, "color": color})
        return {"id": l["id"], "titulo": l["title"], "color": l.get("color"), "creada": True}

    # ---------- Operaciones ----------
    def listar_tableros(self) -> list[dict]:
        return [
            {
                "id": b["id"],
                "titulo": b["title"],
                "archivado": bool(b.get("archived")),
                "compartido_con": [
                    (a.get("participant") or {}).get("uid") for a in b.get("acl") or []
                ],
                "puede_editar": (b.get("permissions") or {}).get("PERMISSION_EDIT", False),
            }
            for b in self._deck("GET", "/boards")
            if not b.get("deletedAt")
        ]

    def obtener_tablero(self, tablero: str | int) -> dict:
        bid = self.resolver_tablero(tablero)
        b = self._deck("GET", f"/boards/{bid}")
        return {
            "id": b["id"],
            "titulo": b["title"],
            "etiquetas": [{"id": l["id"], "titulo": l["title"]} for l in b.get("labels") or []],
            "usuarios": [u.get("uid") for u in b.get("users") or []],
            "propietario": (b.get("owner") or {}).get("uid"),
        }

    def listar_columnas(self, tablero: str | int, incluir_tarjetas: bool = True) -> list[dict]:
        bid = self.resolver_tablero(tablero)
        res = []
        for s in self._stacks(bid):
            item: dict[str, Any] = {"id": s["id"], "titulo": s["title"], "orden": s.get("order")}
            tarjetas = s.get("cards") or []
            item["num_tarjetas"] = len(tarjetas)
            if incluir_tarjetas:
                item["tarjetas"] = [self._compactar(c) for c in tarjetas]
            res.append(item)
        return res

    def buscar_tarjetas(self, tablero: str | int, texto: str, limite: int = 25) -> list[dict]:
        bid = self.resolver_tablero(tablero)
        q = texto.strip().lower()
        if not q:
            raise DeckError("El texto de busqueda esta vacio.")
        out = []
        for s in self._stacks(bid):
            for c in s.get("cards") or []:
                if q in (c.get("title") or "").lower() or q in (c.get("description") or "").lower():
                    out.append(self._compactar(c, s["title"]))
                    if len(out) >= limite:
                        return out
        return out

    def actividad_reciente(
        self, tablero: str | int, dias: int = 7, columna: str | int | None = None, limite: int = 50
    ) -> list[dict]:
        """Tarjetas modificadas en los ultimos N dias (mas recientes primero).

        Una tarjeta cuenta como actividad si su ultima modificacion cae en la ventana. Si Deck
        informa `completada` para la tarjeta, se incluye para distinguir cierres de ediciones.
        """
        if dias < 1:
            raise DeckError("dias debe ser 1 o mas.")
        bid = self.resolver_tablero(tablero)
        desde = self._ahora() - timedelta(days=dias)
        stacks = self._stacks(bid)
        if columna is not None:
            stacks = [self.resolver_columna(bid, columna)]
            stacks = [s for s in self._stacks(bid) if s["id"] == stacks[0]["id"]]
        out = []
        for st in stacks:
            for c in st.get("cards") or []:
                item = self._compactar(c, st["title"])
                if item["modificada"] and datetime.fromisoformat(item["modificada"]) >= desde:
                    item["editor"] = c.get("lastEditor")
                    out.append(item)
        out.sort(key=lambda x: x["modificada"], reverse=True)
        return out[:limite]

    def crear_columna(self, tablero: str | int, titulo: str, orden: int | None = None) -> dict:
        bid = self.resolver_tablero(tablero)
        if orden is None:
            orden = len(self._stacks(bid))
        s = self._deck("POST", f"/boards/{bid}/stacks", {"title": titulo, "order": orden})
        return {"id": s["id"], "titulo": s["title"], "orden": s.get("order")}

    def crear_tarjeta(
        self,
        tablero: str | int,
        columna: str | int,
        titulo: str,
        descripcion: str = "",
        vence: str | None = None,
    ) -> dict:
        bid = self.resolver_tablero(tablero)
        st = self.resolver_columna(bid, columna)
        orden = len(st.get("cards") or [])
        cuerpo: dict[str, Any] = {
            "title": titulo,
            "type": "plain",
            "order": orden,
            "description": descripcion,
        }
        f = normalizar_fecha(vence, self.config.tz_offset)
        if f:
            cuerpo["duedate"] = f
        c = self._deck("POST", f"/boards/{bid}/stacks/{st['id']}/cards", cuerpo)
        return self._compactar(c, st["title"])

    def actualizar_tarjeta(
        self,
        tablero: str | int,
        tarjeta_id: int,
        titulo: str | None = None,
        descripcion: str | None = None,
        vence: str | None = None,
    ) -> dict:
        """Solo cambia lo enviado. vence="" quita la fecha; None la deja igual."""
        bid = self.resolver_tablero(tablero)
        st, actual = self.localizar_tarjeta(bid, tarjeta_id)
        owner = actual.get("owner")
        if isinstance(owner, dict):
            owner = owner.get("uid") or owner.get("primaryKey")
        cuerpo: dict[str, Any] = {
            "title": titulo if titulo is not None else actual["title"],
            "description": descripcion if descripcion is not None else actual.get("description") or "",
            "type": actual.get("type") or "plain",
            "owner": owner or self.config.user,
            "order": actual.get("order", 0),
        }
        if vence is None:
            if actual.get("duedate"):
                cuerpo["duedate"] = actual["duedate"]
        else:
            f = normalizar_fecha(vence, self.config.tz_offset)
            if f:
                cuerpo["duedate"] = f
        c = self._deck("PUT", f"/boards/{bid}/stacks/{st['id']}/cards/{tarjeta_id}", cuerpo)
        return self._compactar(c, st["title"])

    def mover_tarjeta(
        self, tablero: str | int, tarjeta_id: int, columna_destino: str | int, orden: int | None = None
    ) -> dict:
        bid = self.resolver_tablero(tablero)
        origen, _ = self.localizar_tarjeta(bid, tarjeta_id)
        destino = self.resolver_columna(bid, columna_destino)
        if orden is None:
            orden = len(destino.get("cards") or [])
        self._deck(
            "PUT",
            f"/boards/{bid}/stacks/{origen['id']}/cards/{tarjeta_id}/reorder",
            {"stackId": destino["id"], "order": orden},
        )
        return {"tarjeta_id": tarjeta_id, "de": origen["title"], "a": destino["title"], "orden": orden}

    def _accion_tarjeta(self, tablero, tarjeta_id, accion: str, cuerpo: dict | None = None) -> dict:
        """PUT sobre una accion de tarjeta y devuelve la tarjeta ya actualizada."""
        bid = self.resolver_tablero(tablero)
        st, _ = self.localizar_tarjeta(bid, tarjeta_id)
        self._deck("PUT", f"/boards/{bid}/stacks/{st['id']}/cards/{tarjeta_id}/{accion}", cuerpo)
        _, c = self.localizar_tarjeta(bid, tarjeta_id)
        return self._compactar(c, st["title"])

    def asignar_etiqueta(self, tablero, tarjeta_id: int, etiqueta: str | int, quitar: bool = False) -> dict:
        bid = self.resolver_tablero(tablero)
        lid = self.resolver_etiqueta(bid, etiqueta)
        return self._accion_tarjeta(
            bid, tarjeta_id, "removeLabel" if quitar else "assignLabel", {"labelId": lid}
        )

    def asignar_usuario(self, tablero, tarjeta_id: int, usuario: str, quitar: bool = False) -> dict:
        bid = self.resolver_tablero(tablero)
        return self._accion_tarjeta(
            bid, tarjeta_id, "unassignUser" if quitar else "assignUser", {"userId": usuario}
        )

    def archivar_tarjeta(self, tablero, tarjeta_id: int) -> dict:
        bid = self.resolver_tablero(tablero)
        st, c = self.localizar_tarjeta(bid, tarjeta_id)
        self._deck("PUT", f"/boards/{bid}/stacks/{st['id']}/cards/{tarjeta_id}/archive")
        return {"archivada": True, "id": tarjeta_id, "titulo": c.get("title"), "columna": st["title"]}

    def eliminar_tarjeta(self, tablero, tarjeta_id: int) -> dict:
        bid = self.resolver_tablero(tablero)
        st, c = self.localizar_tarjeta(bid, tarjeta_id)
        self._deck("DELETE", f"/boards/{bid}/stacks/{st['id']}/cards/{tarjeta_id}")
        return {"eliminada": True, "id": tarjeta_id, "titulo": c.get("title")}

    def listar_comentarios(self, tarjeta_id: int, limite: int = 20) -> list[dict]:
        data = self._ocs("GET", f"/cards/{tarjeta_id}/comments") or []
        return [
            {
                "id": m.get("id"),
                "autor": m.get("actorId"),
                "fecha": m.get("creationDateTime"),
                "mensaje": m.get("message"),
            }
            for m in data[:limite]
        ]

    def comentar_tarjeta(self, tarjeta_id: int, mensaje: str) -> dict:
        if not mensaje.strip():
            raise DeckError("El comentario esta vacio.")
        m = self._ocs("POST", f"/cards/{tarjeta_id}/comments", {"message": mensaje}) or {}
        return {"id": m.get("id"), "autor": m.get("actorId"), "mensaje": m.get("message")}
