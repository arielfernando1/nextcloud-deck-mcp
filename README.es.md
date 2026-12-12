# nextcloud-deck-mcp

[English](README.md)

Servidor [MCP](https://modelcontextprotocol.io) (Model Context Protocol) para [Nextcloud Deck](https://apps.nextcloud.com/apps/deck). Permite que un cliente MCP, como Claude Desktop o Claude Code, consulte y gestione tableros, columnas (stacks), tarjetas, etiquetas y comentarios mediante la API REST de Deck.

- 16 herramientas para el flujo Kanban diario, más `delete_card`, que hay que habilitar expresamente.
- Tableros, columnas y etiquetas se pueden indicar por nombre o por id. Las fechas aceptan `YYYY-MM-DD`.
- Seguro por defecto: modo de solo lectura, eliminación desactivada y credenciales que nunca aparecen en registros ni errores.
- Salida compacta, con vistas previas cortas de las descripciones, para que los tableros grandes no saturen el contexto del modelo.

## Requisitos

- Python 3.10 o superior.
- Un servidor Nextcloud con la aplicación Deck habilitada. Se ha usado con Nextcloud 34. Otras versiones que expongan la API REST v1.0 de Deck deberían funcionar, y se agradecen reportes.
- Una **contraseña de aplicación**: Ajustes > Seguridad > Dispositivos y sesiones. No use la contraseña de su cuenta.

## Instalación

```bash
pip install nextcloud-deck-mcp
```

O ejecútelo sin instalar, con [uv](https://docs.astral.sh/uv/):

```bash
uvx nextcloud-deck-mcp
```

Desde el código fuente:

```bash
git clone https://github.com/arielfernando1/nextcloud-deck-mcp.git
cd nextcloud-deck-mcp
pip install -e .
```

## Configuración

Todo se define con variables de entorno.

| Variable | Obligatoria | Descripción |
|---|---|---|
| `NC_URL` | sí | URL base de Nextcloud, por ejemplo `https://nube.ejemplo.com` o `https://ejemplo.com/nextcloud` |
| `NC_USER` | sí | Su usuario (UID) de Nextcloud, no el correo |
| `NC_APP_PASSWORD` | sí | La contraseña de aplicación |
| `NC_TZ_OFFSET` | no | Zona horaria para las fechas, por ejemplo `-05:00`. Por defecto, la del equipo que ejecuta el servidor |
| `NC_DECK_READONLY` | no | Con `1` solo se registran las herramientas de lectura |
| `NC_DECK_ALLOW_DELETE` | no | Con `1` se habilita `delete_card` (que además exige `confirm=true`) |

Si Nextcloud está en un subdirectorio, inclúyalo en `NC_URL`.

### Claude Desktop

Agregue el servidor en `claude_desktop_config.json` (en Windows `%APPDATA%\Claude\`, en macOS `~/Library/Application Support/Claude/`):

```json
{
  "mcpServers": {
    "nextcloud-deck": {
      "command": "uvx",
      "args": ["nextcloud-deck-mcp"],
      "env": {
        "NC_URL": "https://nube.ejemplo.com",
        "NC_USER": "su-usuario",
        "NC_APP_PASSWORD": "su-contraseña-de-aplicación",
        "NC_DECK_READONLY": "1"
      }
    }
  }
}
```

Si lo instaló con `pip`, use `"command": "python"` y `"args": ["-m", "nextcloud_deck_mcp"]`, con el mismo Python donde instaló el paquete. Después reinicie Claude Desktop por completo. Se recomienda empezar con `NC_DECK_READONLY=1` y quitarlo cuando la lectura funcione.

### Claude Code

```bash
claude mcp add nextcloud-deck \
  -e NC_URL=https://nube.ejemplo.com -e NC_USER=su-usuario \
  -e NC_APP_PASSWORD="$NCPW" -e NC_DECK_READONLY=1 \
  -- uvx nextcloud-deck-mcp
```

## Herramientas

| Herramienta | Qué hace | Tipo |
|---|---|---|
| `list_boards` | Sus tableros, con quién los comparte y si puede editarlos | lectura |
| `get_board` | Etiquetas, usuarios y propietario de un tablero | lectura |
| `list_stacks` | Columnas de un tablero con sus tarjetas (vistas previas cortas de la descripción) | lectura |
| `get_card` | Una tarjeta con su descripción completa | lectura |
| `search_cards` | Búsqueda por texto en títulos y descripciones | lectura |
| `recent_activity` | Tarjetas modificadas en los últimos N días, con fechas de creación, modificación y cierre | lectura |
| `list_comments` | Comentarios de una tarjeta | lectura |
| `create_stack` | Agrega una columna al final del tablero | escritura |
| `create_card` | Crea una tarjeta en una columna, con descripción y fecha | escritura |
| `update_card` | Cambia título, descripción o fecha (solo lo que envíe) | escritura |
| `move_card` | Mueve o reordena una tarjeta | escritura |
| `create_label` | Crea una etiqueta (no duplica una existente) | escritura |
| `assign_label` | Asigna o quita una etiqueta existente | escritura |
| `assign_user` | Asigna o desasigna un usuario | escritura |
| `archive_card` | Archiva una tarjeta (reversible desde Deck) | escritura |
| `add_comment` | Comenta una tarjeta | escritura |
| `delete_card` | Elimina una tarjeta de forma definitiva | desactivada por defecto |

Ejemplos de uso: "lista mis tableros", "crea una tarjeta 'Preparar informe' en To do del tablero Trabajo, para el viernes, con la etiqueta Alta", "¿qué se completó la última semana en Trabajo?".

## Seguridad

- Las credenciales se leen solo del entorno y nunca se registran ni aparecen en los mensajes de error.
- Cada petición se ejecuta con los permisos del usuario de la contraseña de aplicación. Use una contraseña dedicada por integración para poder revocarla por separado.
- La eliminación está desactivada por defecto y exige `NC_DECK_ALLOW_DELETE=1` y `confirm=true`. Prefiera `archive_card`.
- Los títulos, descripciones y comentarios de las tarjetas son texto de terceros que llega al modelo y puede contener instrucciones dirigidas a él (inyección de instrucciones). No guarde secretos ni datos personales en las tarjetas y tenga cuidado con tableros compartidos con personas de poca confianza.
- Las tarjetas archivadas no aparecen en los listados de Deck, así que tampoco en `list_stacks`, `search_cards` ni `recent_activity`.

## Desarrollo

```bash
pip install -e ".[dev]"
pytest
```

Las pruebas usan un Deck simulado en memoria y no requieren red ni credenciales. La integración continua las ejecuta en Python 3.10 a 3.13.

## Pendiente

Aún no están implementados los adjuntos, la creación y el uso compartido de tableros, la edición y eliminación de etiquetas, los ítems de checklist estructurados ni las operaciones por lote. Se aceptan issues y pull requests.

## Licencia

[MIT](LICENSE)
