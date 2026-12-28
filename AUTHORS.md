# Authors

OpenSWMM MCP Server is built on the [openswmm.engine](https://github.com/HydroCouple/openswmm.engine) and the [FastMCP](https://gofastmcp.com/) framework by the contributors listed below.

## Architect and Director

- **Caleb Buahin** @cbuahin -- Architect and primary developer of the OpenSWMM MCP server (FastMCP integration, tool design, session management, authentication, CI/CD).

## Contributors

- **Corinne Wiesner-Friedman** ([@corinne-wf-home](https://github.com/corinne-wf-home)) -- Provenance ledger: sources, locate and tally tools, and the model-provenance skill.
- **Raza Ali** ([@razaali10](https://github.com/razaali10)) -- First versions of the design-storm-check, model-qa-check and overland-flood-mapping skills; found that `fastmcp[auth]` does not exist and that tools on a mounted server get an empty lifespan context.

## AI-Assisted Development

Portions of the OpenSWMM MCP server codebase were developed with the assistance of:

- **Claude** (Anthropic) -- Code generation, architecture design, test development, documentation.
