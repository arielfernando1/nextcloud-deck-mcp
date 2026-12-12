# nextcloud-deck-mcp

Servidor MCP (Model Context Protocol) para Nextcloud Deck, construido sobre su API REST v1.0. Permite que un cliente MCP, como Claude Desktop o Claude Code, consulte y gestione tableros, columnas, tarjetas, etiquetas y comentarios.

## Herramientas

| Herramienta | Descripción | Modo |
|---|---|---|
| `listar_tableros` | Tableros del usuario, con quién los comparte y si puede editarlos | lectura |
| `obtener_tablero` | Etiquetas, usuarios y propietario de un tablero | lectura |
| `listar_columnas` | Columnas de un tablero, con sus tarjetas compactas | lectura |
| `buscar_tarjetas` | Búsqueda por texto en título y descripción | lectura |
| `actividad_reciente` | Tarjetas modificadas en los últimos N días, con fechas de creación, modificación y cierre | lectura |
| `listar_comentarios` | Comentarios de una tarjeta | lectura |
| `crear_columna` | Crea una columna al final del tablero | escritura |
| `crear_tarjeta` | Crea una tarjeta en una columna | escritura |
| `actualizar_tarjeta` | Cambia título, descripción o fecha de vencimiento | escritura |
| `mover_tarjeta` | Mueve o reordena una tarjeta | escritura |
| `crear_etiqueta` | Crea una etiqueta (no duplica si ya existe) | escritura |
| `asignar_etiqueta` | Asigna o quita una etiqueta existente | escritura |
| `asignar_usuario` | Asigna o desasigna un usuario | escritura |
| `archivar_tarjeta` | Archiva una tarjeta (reversible desde Deck) | escritura |
| `comentar_tarjeta` | Agrega un comentario | escritura |
| `eliminar_tarjeta` | Elimina una tarjeta de forma definitiva | desactivada por defecto |

Los tableros, columnas y etiquetas se pueden indicar por nombre (exacto o parcial) o por id. Las fechas de vencimiento aceptan `YYYY-MM-DD`, que se interpreta como las 23:59 en la zona configurada, o ISO 8601.

## Requisitos

- Python 3.10 o superior.
- Nextcloud con la aplicación Deck habilitada.
- Una contraseña de aplicación (Ajustes > Seguridad > Dispositivos y sesiones). No use la contraseña de la cuenta.

## Instalación

```bash
git clone https://github.com/arielfernando1/nextcloud-deck-mcp.git
cd nextcloud-deck-mcp
pip install -e .
```

## Configuración

Todo se define con variables de entorno:

| Variable | Obligatoria | Descripción |
|---|---|---|
| `NC_URL` | sí | URL base de Nextcloud, por ejemplo `https://servidor/nextcloud` |
| `NC_USER` | sí | Usuario (UID) de Nextcloud, no el correo |
| `NC_APP_PASSWORD` | sí | Contraseña de aplicación |
| `NC_TZ_OFFSET` | no | Zona horaria para fechas, por defecto `-05:00` |
| `NC_DECK_READONLY` | no | Con `1`, solo se registran las herramientas de lectura |
| `NC_DECK_ALLOW_DELETE` | no | Con `1`, habilita `eliminar_tarjeta` (exige además `confirmar=true`) |

### Claude Desktop

Agregue el servidor en `claude_desktop_config.json` (en Windows, `%APPDATA%\Claude\`):

```json
{
  "mcpServers": {
    "nextcloud-deck": {
      "command": "python",
      "args": ["C:\\ruta\\a\\nextcloud-deck-mcp\\server.py"],
      "env": {
        "NC_URL": "https://servidor/nextcloud",
        "NC_USER": "usuario",
        "NC_APP_PASSWORD": "contraseña-de-aplicación",
        "NC_DECK_READONLY": "1"
      }
    }
  }
}
```

Reinicie Claude Desktop por completo. Se recomienda empezar con `NC_DECK_READONLY=1` y quitarlo cuando la lectura funcione.

### Claude Code

```bash
claude mcp add nextcloud-deck \
  -e NC_URL=https://servidor/nextcloud -e NC_USER=usuario \
  -e NC_APP_PASSWORD="$NCPW" -e NC_DECK_READONLY=1 \
  -- python /ruta/a/nextcloud-deck-mcp/server.py
```

## Seguridad

- Las credenciales se leen solo del entorno y no se registran ni aparecen en los mensajes de error.
- Eliminar tarjetas está desactivado por defecto. Para borrar, prefiera `archivar_tarjeta`.
- Cada petición se ejecuta con los permisos del usuario de la contraseña de aplicación. Use una contraseña dedicada por integración, para poder revocarla por separado.
- Las descripciones de las tarjetas llegan al modelo. Evite guardar contraseñas o datos personales en ellas.

## Pruebas

```bash
pip install -e ".[dev]"
pytest
```

Las pruebas usan un Deck simulado en memoria y no requieren red ni credenciales.

## Notas

- Si Nextcloud está en un subdirectorio, incluya la ruta en `NC_URL`. El servidor usa `index.php/apps/deck/api/v1.0`.
- Los comentarios usan la API OCS de Nextcloud. Si hay un proxy o Cloudflare delante, asegúrese de que no bloquee la ruta `/ocs/v2.php` ni la cabecera `OCS-APIREQUEST`.
- Las tarjetas archivadas no aparecen en los listados de Deck.
