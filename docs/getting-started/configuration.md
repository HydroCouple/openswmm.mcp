# Configuration

The OpenSWMM MCP Server is configured through environment variables, all
prefixed with `OPENSWMM_MCP_`. These can be set in your shell, in a `.env`
file, or in the Claude Code MCP server configuration.

## Environment Variables

| Variable | Type | Default | Description |
|---|---|---|---|
| `OPENSWMM_MCP_WORKING_DIR` | `str` | `"./"` | Base directory for model files and session working directories. |
| `OPENSWMM_MCP_MAX_SESSIONS` | `int` | `5` | Maximum number of concurrent simulation sessions. |
| `OPENSWMM_MCP_TRANSPORT` | `str` | `"stdio"` | Transport mode: `"stdio"`, `"http"`, or `"sse"`. |
| `OPENSWMM_MCP_HTTP_PORT` | `int` | `8080` | Port for HTTP/SSE transport (ignored for stdio). |
| `OPENSWMM_MCP_LOG_LEVEL` | `str` | `"INFO"` | Logging level: `DEBUG`, `INFO`, `WARNING`, `ERROR`. |
| `OPENSWMM_MCP_TOOLSETS` | `str` | `"core"` | Tool sets to register: `core` (16 tools), `gym` (5 tools), `platform` (9 tools) and `ledger` (3 tools), comma-separated. |
| `OPENSWMM_MCP_PLATFORM_URL` | `str` | `None` | The hydrocouple.platform control plane (platform toolset). |
| `OPENSWMM_MCP_PLATFORM_TOKEN` | `str` | `None` | An agent session credential (`hcps_...`) for the platform toolset. |
| `OPENSWMM_MCP_PLATFORM_PROJECT_ID` | `str` | `None` | The platform project used when a tool call names none. |
| `OPENSWMM_MCP_LOCAL_MANIFESTS` | `bool` | `false` | Write platform-format revision and attempt manifests for each local run under `<session>/local/` (needs the `platform` extra). It packages the model and copies the report and binary output. |
| `OPENSWMM_MCP_ENABLE_PYTHON` | `bool` | `false` | Register `run_python` (stdio transport only). |
| `OPENSWMM_MCP_OAUTH_ISSUER` | `str` | `None` | OAuth token issuer URL (HTTP transport only). |
| `OPENSWMM_MCP_OAUTH_AUDIENCE` | `str` | `None` | OAuth audience identifier (HTTP transport only). |
| `OPENSWMM_MCP_JWT_JWKS_URL` | `str` | `None` | JWKS endpoint for JWT verification (HTTP transport only). |

## Tool sets

The default `core` set is 16 tools, about 19k characters of definitions.
`core,gym` adds the five `gym_*` tools (about 21k characters in all) and needs
the `gym` extra (`pip install 'openswmm.mcp[gym]'`); if the extra is missing,
the server refuses to start and names it.

`core,platform` adds the nine `platform_*` tools (`platform_finding` also needs the
`ontology` extra) and needs the `platform` extra
(`pip install 'openswmm.mcp[platform]'`) with `OPENSWMM_MCP_PLATFORM_URL`,
`OPENSWMM_MCP_PLATFORM_TOKEN` (an agent session credential, `hcps_...`, never a person's
sign-in token) and optionally `OPENSWMM_MCP_PLATFORM_PROJECT_ID`.

Spatial queries (`locate` with a point or a buffer, and `sources` with `rule="nearest"`) need the `ledger` extra (`pip install 'openswmm.mcp[ledger]'`).

`OPENSWMM_MCP_ENABLE_PYTHON=true` adds `run_python`, which runs Python with a
session's `Solver` in scope. It runs code with the server's own permissions,
so it is off by default and never registered on the HTTP or SSE transports.

A refused tool call (a missing argument, a lifecycle phase, an unknown field)
is logged as one line rather than a traceback; the client receives the reason
as the tool error.

## Installed skills

Besides its bundled skills, the server serves the skills that SWMMVis installed
from the HydroCouple Registry into the per-user component folder:

| Platform | Folder |
|---|---|
| macOS | `~/Library/Application Support/hydrocouple/components` |
| Linux | `${XDG_DATA_HOME:-~/.local/share}/hydrocouple/components` |
| Windows | `%LOCALAPPDATA%\hydrocouple\components` |

Set `HYDROCOUPLE_COMPONENTS_HOME` to read another folder; SWMMVis uses the same
variable. The server only reads the folder, each time skills are listed or
loaded, so no restart is needed after an install. A folder that does not exist
is not an error. An installed skill that fails a check is left out and the
reason is logged. One check is that the component's manifest and the skill's
`SKILL.md` still have the size and SHA-256 that SWMMVis recorded when it
installed them, so a skill edited in place is no longer served. See
[Resources](../user-guide/resources.md).

## Claude Desktop

Add the server to `claude_desktop_config.json` (on macOS in
`~/Library/Application Support/Claude/`, on Windows in `%APPDATA%\Claude\`).
Claude Desktop does not read your shell's `PATH`, so give the full path of the
Python environment where `openswmm.mcp` is installed:

```json
{
  "mcpServers": {
    "openswmm": {
      "command": "/path/to/venv/bin/python",
      "args": ["-m", "openswmm_mcp"],
      "env": {
        "OPENSWMM_MCP_WORKING_DIR": "/Users/me/swmm-models",
        "OPENSWMM_MCP_TOOLSETS": "core,gym"
      }
    }
  }
}
```

Restart Claude Desktop after editing the file.

## Claude Code JSON Configuration

When using the server with Claude Code, configure it in
`.claude/settings.json`:

```json
{
  "mcpServers": {
    "openswmm": {
      "command": "openswmm.mcp",
      "args": [],
      "env": {
        "OPENSWMM_MCP_WORKING_DIR": "/Users/me/swmm-models",
        "OPENSWMM_MCP_MAX_SESSIONS": "10",
        "OPENSWMM_MCP_LOG_LEVEL": "DEBUG"
      }
    }
  }
}
```

## Transport Modes

### stdio (default)

The default transport mode. The server communicates over standard input/output
and is intended for use with MCP clients like Claude Code that manage the
server process directly. No authentication is required.

```bash
OPENSWMM_MCP_TRANSPORT=stdio openswmm.mcp
```

### HTTP

Runs the server as an HTTP endpoint with optional OAuth/JWT authentication.
Suitable for multi-user or remote deployments.

```bash
OPENSWMM_MCP_TRANSPORT=http \
OPENSWMM_MCP_HTTP_PORT=8080 \
OPENSWMM_MCP_OAUTH_ISSUER=https://accounts.example.com \
OPENSWMM_MCP_OAUTH_AUDIENCE=openswmm-mcp \
OPENSWMM_MCP_JWT_JWKS_URL=https://accounts.example.com/.well-known/jwks.json \
openswmm.mcp
```

### SSE (Server-Sent Events)

Similar to HTTP but uses Server-Sent Events for streaming progress updates.
Useful for browser-based clients.

```bash
OPENSWMM_MCP_TRANSPORT=sse \
OPENSWMM_MCP_HTTP_PORT=8080 \
openswmm.mcp
```

## Authentication (HTTP Transport)

When the transport is set to `http` or `sse`, the server supports two
authentication methods:

1. **OAuth**: For interactive users authenticating through a browser-based
   flow. Configure `OPENSWMM_MCP_OAUTH_ISSUER` and
   `OPENSWMM_MCP_OAUTH_AUDIENCE`.

2. **JWT**: For service-to-service authentication (API keys, CI/CD pipelines).
   Configure `OPENSWMM_MCP_JWT_JWKS_URL` and `OPENSWMM_MCP_OAUTH_AUDIENCE`.

Both methods can be active simultaneously. When using stdio transport,
authentication is bypassed entirely.
