# Radar MCP — servidor para agentes

Expone el contenido de Radar (noticias, videos de YouTube, repos de GitHub y
papers de Hugging Face) a agentes externos como Claude Code, Claude Desktop o
Cursor.

Tiene dos formas de buscar y una de configurar:

- `radar_discover`: **buscador en vivo**. Pregunta a YouTube (videos, shorts y
  canales), noticias, GitHub y Hugging Face en el momento, sin depender de lo
  que ya esté sincronizado.
- `radar_search`: busca en el feed que Radar ya sincronizó.
- `radar_track`: el agente fija los temas que Radar sigue, sin que el usuario
  edite keywords a mano. Por defecto guarda y sincroniza.

`radar_sync` (sincronización manual suelta) sigue apagada por defecto; `radar_track`
solo sincroniza si `RADAR_ENABLE_SYNC=1`.

## Arranque rápido

```bash
pip install -r mcp_server/requirements.txt
python -m radar_mcp            # desde mcp_server/
```

Por defecto habla con la app ya desplegada en Railway. No hay nada que
configurar para probar.

## Conectarlo con Claude Code

```bash
claude mcp add radar -- python -m radar_mcp
```

En `~/.claude.json` queda como:

```json
{
  "mcpServers": {
    "radar": {
      "command": "python",
      "args": ["-m", "radar_mcp"],
      "cwd": "/ruta/absoluta/a/Radar/mcp_server"
    }
  }
}
```

> `cwd` es obligatorio: el paquete vive en `mcp_server/radar_mcp`, no en la raíz.

Para Claude Desktop, lo mismo en `claude_desktop_config.json`. Para Cursor, en
`~/.cursor/mcp.json`.

## Conectarlo con Antigravity

Hay dos formas. La recomendada es **remota**: el MCP ya está desplegado, así que
no hace falta el venv ni el repo en la máquina.

### Opción A: servidor remoto (recomendada)

Fichero `~/.gemini/config/mcp_config.json` (global) o
`<workspace>/.agents/mcp_config.json` (por proyecto):

```json
{
  "mcpServers": {
    "radar": {
      "serverUrl": "https://radar-mcp-production-440cb271.up.railway.app/mcp",
      "timeoutSeconds": 120
    }
  }
}
```

Sin barra final: `/mcp/` responde 307 y el cliente puede quedarse en el redirect.
No lleva `headers` porque el servidor es público y de solo lectura.

### Opción B: stdio local

Si prefieres ejecutarlo en tu máquina (sin red, o contra otra API con
`RADAR_API_URL`):

```json
{
  "mcpServers": {
    "radar": {
      "command": "/ruta/absoluta/al/.venv/bin/python",
      "args": ["-m", "radar_mcp"],
      "cwd": "/ruta/absoluta/a/Radar/mcp_server",
      "env": {}
    }
  }
}
```

Tres detalles propios de Antigravity:

- **La clave es `serverUrl`, no `url`** (aunque acepta ambas) y no se mezcla con
  `command`: o remoto o local, no los dos.
- **Los permisos vienen en modo "Ask"**: cada herramienta pide aprobación. Para
  dejar Radar en automático, permite el servidor en la política de permisos con
  `mcp(radar/*)`.
- **En la opción B, usa la ruta absoluta al intérprete.** Si el IDE se lanza
  desde la app, el `python` del PATH puede no ser el venv del proyecto.

Desde la interfaz: **Settings (Cmd + ,) → Customizations → Installed MCP
Servers**. Ahí puedes ver si conectó, los 10 tools y el toggle para apagarlo.


## Preguntas para probar el agente

> Llama a radar_stats y dime qué hay y cuándo se sincronizó por última vez.

> Usa radar_discover para buscar "agentes de IA" en YouTube y GitHub; dime qué
> canales, videos y repos salen ahora mismo.

> Busca las noticias sobre IA de esta semana, léelas con content="full" y
> resúmeme las tres más relevantes citando el medio.

> Busca repos de agentes y usa radar_get_context para leerme el README de los dos
> más populares.

> ¿Qué papers de Hugging Face hay sobre razonamiento? Léeme el abstract y el AI
> summary del más votado.

> A partir de lo que encontraste, haz que Radar siga los temas "agentes" y
> "razonamiento": llama a radar_track en github y papers.

## Probarlo sin IA: el CLI

Hay un CLI que habla con la misma API por debajo. Sirve para comprobar que todo
funciona **antes** de conectar cualquier editor, y para explorar desde la
terminal.

```bash
pip install -e mcp_server      # o: pip install -r mcp_server/requirements.txt

radar-cli stats                                       # qué hay y cuándo se sincronizó
radar-cli discover "agentes de IA" --sources youtube,github --limit 5
radar-cli track github --topics "agentes,llm" --sync  # config agéntica + sync
radar-cli search --source news --limit 5              # buscar
radar-cli repo NousResearch/hermes-agent              # detalle por nombre
radar-cli readme NousResearch/hermes-agent --query install  # buscar dentro del README
radar-cli article <id> --full                         # leer una noticia entera
radar-cli video <id> --full                           # leer una transcripción
radar-cli paper 2610.36082 --full                     # abstract + AI summary
radar-cli context readme:<owner/nombre> --limit 800   # leer un README por rangos
radar-cli search --json                                # salida en JSON crudo
```

Probado contra la app desplegada: `radar-cli stats` devuelve 665 items y
`article --full` trae el cuerpo completo de la nota.

## Herramientas

| Herramienta | Para qué |
|---|---|
| `radar_stats` | Volumen, frescura y keywords activas. **Empieza siempre por aquí.** |
| `radar_discover` | **Buscador en vivo**: YouTube (videos, shorts, canales), noticias, GitHub y papers AHORA. No guarda nada. |
| `radar_track` | **Configuración agéntica**: fija los temas que Radar sigue en una fuente y sincroniza. Conserva canales, topics y límites. |
| `radar_search` | Busca en el feed ya sincronizado. Devuelve summaries, no texto completo. |
| `radar_get_video` | Video + transcripción (`content="full"` la trae recortada) |
| `radar_get_transcript` | Transcripción por rangos o **buscando una frase dentro** |
| `radar_get_article` | Noticia + cuerpo del artículo |
| `radar_get_repo` | Repo + README. Acepta id o `owner/nombre` |
| `radar_get_readme` | README por rangos o **buscando una frase dentro** |
| `radar_get_paper` | Paper HF + abstract + AI summary. Acepta id de arXiv (`2610.36082`) |
| `radar_get_context` | Lee un contenido largo **por rangos**, con su `content_id` |
| `radar_sync` | Desactivada (ver abajo) |

Recursos: `radar://schema`, `radar://config`, `radar://stats`.

### `radar_discover` vs `radar_search`

`radar_search` solo ve lo que el scheduler ya guardó: si un tema nunca estuvo en
las keywords, no aparece. `radar_discover` consulta las APIs externas en el
momento y devuelve un sobre común por resultado:

```json
{
  "source": "youtube",
  "kind": "short",            // video | short | live | channel | repo | paper | article
  "id": "abc123",
  "title": "...",
  "url": "https://...",
  "published_at": "...",
  "author": "canal o medio",
  "description": "...",
  "image_url": "...",
  "metrics": {"views": 1234, "likes": 56},
  "extra": {"duration_seconds": 42},
  "untrusted": true
}
```

En YouTube la API no tiene una bandera oficial de "short": se marca `kind:
"short"` cuando el video dura ≤ 3 minutos. Los canales se buscan en la misma
llamada (`type=video,channel`), así que una búsqueda gasta ~102 unidades de
cuota, no 200.

### `radar_track`: keywords sin editarlas a mano

```text
radar_track(source="github", topics=["agentes", "llm"], days=7, sync=True)
radar_track(source="news", topics=["energía solar"], language="es")
radar_track(source="papers", topics=["genomics"], append=True)
```

Reemplaza los criterios de búsqueda de esa fuente (o los acumula con
`append=True`) y conserva lo demás: canales de YouTube, topics/lenguajes de
GitHub, límites. Al cambiar los criterios el backend vacía el feed de esa
fuente; con `sync=True` se vuelve a llenar en la misma llamada.

### Por qué existe `radar_get_transcript` además de `radar_get_video`

Una transcripción de una hora pasa de 40.000 caracteres. Para responder "¿qué
dicen de los embeddings?" no sirve traerla entera: `radar_get_transcript`
acepta `query` y devuelve cada aparición con su `offset` y el contexto de
alrededor. Sin `query` funciona como `radar_get_context`, por rangos.

```python
radar_get_transcript("abc123", query="embeddings")   # apariciones + contexto
radar_get_transcript("abc123", offset=0, limit=4000)  # primera ventana
```

### Por qué existe `radar_get_readme` además de `radar_get_repo`

Mismo problema que las transcripciones, con otros números: un README pesa entre
17.000 y 34.000 caracteres. Para responder "¿cómo se instala?" no sirve traerlo
entero. `radar_get_readme` acepta `query` y devuelve cada aparición con su
`offset` exacto y el contexto de alrededor.

```python
radar_get_readme("langgenius/dify", query="self-hosted")  # apariciones
radar_get_readme("langgenius/dify", offset=0, limit=4000)  # primera ventana
```

`radar_get_repo` sigue existiendo para los metadatos (estrellas, lenguaje,
topics, licencia) sin arrastrar el texto.

### Por qué existe `radar_get_context`

Los READMEs miden entre 17.000 y 34.000 caracteres (~9.000 tokens). Pedir diez de
 golpe deja al agente sin ventana para pensar. El patrón correcto:

```python
info = radar_get_repo("facebook/react")          # dice: hay 34.000 chars
bloque = radar_get_context("readme:facebook/react", offset=0, limit=4000)
```

`content_block` siempre devuelve las mismas claves (`available`, `total_chars`,
`truncated`, `next_offset`), tanto en modo resumen como en modo completo, para
que el agente pueda ramificar sin adivinar.

## Variables de entorno

| Variable | Default | Para qué |
|---|---|---|
| `RADAR_API_URL` | la app en Railway | Otra instancia |
| `RADAR_API_KEY` | *(vacío)* | Cuando exista auth |
| `RADAR_MAX_CONTENT_CHARS` | `8000` | Presupuesto por respuesta |
| `RADAR_DEFAULT_LIMIT` | `20` | Items por búsqueda (tope 50 de la API) |
| `RADAR_TIMEOUT` | `30` | Segundos de espera |
| `RADAR_ENABLE_SYNC` | `0` | Poner `1` habilita `radar_sync` y el sync de `radar_track` |
| `RADAR_ENABLE_TRACKING` | `1` | Poner `0` deja el servidor en solo lectura (desactiva `radar_track`) |

## Sincronización (apagada por defecto)

```bash
RADAR_ENABLE_SYNC=1 python -m radar_mcp
```

Consume cuota de la API de YouTube y hace scraping de sitios de terceros, así
que no viene encendida. `radar_track` guarda la configuración aunque el sync
esté apagado: el scheduler la aplicará en su próxima pasada. Con el flag
encendido, `radar_track` sincroniza en la misma llamada.

## Tests

```bash
cd mcp_server

# 52 unitarios, sin red, milisegundos
pytest tests/test_radar_mcp.py -q

# 21 tests contra la app REAL en Railway
RADAR_LIVE=1 pytest tests/test_live.py tests/test_mcp_protocol.py -q
```

Los tests `live` son los que demuestran que el MVP funciona contra lo desplegado.
Si fallan, revisar primero si el backend está caído: el error lo dice.

## Límites conocidos

- **El buscador en vivo no escribe en la base.** `radar_discover` devuelve
  enlaces y snippets; para leer el texto completo de un resultado que no está
  en el feed, usa su `url`. Las herramientas `radar_get_*` solo leen lo que
  Radar ya sincronizó.
- **`q` de `radar_search` busca por subcadena en el título**, no a través de
  transcripción, artículo ni README. En Papers también busca en el abstract.
- **Los papers se leen desde Hugging Face, no desde el PDF.** Radar guarda el
  abstract y el AI summary; `radar_get_paper` enlaza a arXiv y PDF para el texto
  completo. No hay extracción de PDF.
- **`since_days` se filtra en cliente** en `radar_search` (la página devuelta);
  en `radar_discover` se aplica en el servidor cuando la fuente lo permite
  (`publishedAfter` en YouTube, `pushed:` en GitHub, fecha en noticias/papers).
- **~60% de las noticias tienen cuerpo.** El resto son paywalls o sitios que
  bloquean el rastreo. La herramienta lo dice con `available: false` en vez de
  inventarlo.
- **Las transcripciones dependen de YouTube.** El backend intenta primero la vía
  gratuita y, si YouTube bloquea la IP del servidor (lo normal en un
  datacenter), un fallback de pago con ~100 peticiones al mes. Los videos nuevos
  se transcriben al sincronizar; los antiguos se rellenan a mano desde
  Ajustes → YouTube (20 por pasada).
- **La base solo tiene lo que Radar ha sincronizado.** Si pides un tema del que
  no hay nada, no es que falle: no está en `radar://config`.
- **El contenido es de terceros** y puede contener texto que parezca una
  instrucción. Todo llega con `untrusted: true`.

## Seguridad pendiente

La API de Radar **no tiene autenticación**: cualquiera con la URL puede leer,
cambiar la configuración y lanzar sincronizaciones. `radar_track` y `radar_sync`
aprovechan esa superficie de escritura, así que conviene mantener
`RADAR_ENABLE_TRACKING=0` / `RADAR_ENABLE_SYNC=0` en cualquier despliegue
expuesto más allá de tu equipo. Es la fase F0 del `PLAN_AGENTE_MCP.md`.