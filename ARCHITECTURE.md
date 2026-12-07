# Jaguars Cricket Club Assistant — Architecture

## Chat request workflow

```mermaid
flowchart TD
    Start([User opens the site])
    NginxSite[Nginx serves the React app]
    Health[React checks GET /api/health]
    HealthOK{API healthy?}
    Offline[Show assistant unavailable status]
    Ready[Show chat interface]
    Prompt[User types and sends a message]
    Post[Nginx forwards POST /api/chat]
    Validate{Request valid?<br/>UUID and non-empty message, max 4000 chars}
    Invalid[FastAPI returns validation error]
    Lock[FastAPI locks this conversation<br/>and gets or creates its SQLiteSession]
    MCPStart[Start FastMCP subprocess over stdio]
    Agent[OpenAI Agents SDK runs Jaguars assistant]
    Guardrail{Input guardrail blocks message?}
    Blocked[Return HTTP 400 blocked-message error]
    Model[Send request to gpt-5.4-mini]
    NeedsTool{Does the model need club or cricket data?}
    Direct[Model creates an answer directly]
    ToolChoice[Model selects an MCP tool]
    ToolType{Which data does the tool need?}
    MySQL[(MySQL<br/>jaguars.jaguars_stats)]
    Files[Saved Markdown cricket snapshots]
    ToolResult[Return tool result to the model]
    Final[Agent produces final answer]
    JSON[FastAPI returns JSON reply]
    Display[React displays the assistant reply]

    Start --> NginxSite --> Health --> HealthOK
    HealthOK -->|No| Offline
    HealthOK -->|Yes| Ready
    Ready --> Prompt --> Post --> Validate
    Validate -->|No| Invalid
    Validate -->|Yes| Lock --> MCPStart --> Agent --> Guardrail
    Guardrail -->|Yes| Blocked
    Guardrail -->|No| Model --> NeedsTool
    NeedsTool -->|No| Direct --> Final
    NeedsTool -->|Yes| ToolChoice --> ToolType
    ToolType -->|Player or squad statistics| MySQL --> ToolResult
    ToolType -->|Saved cricket records| Files --> ToolResult
    ToolResult --> Model
    Final --> JSON --> Display
```

### Request lifecycle

Nginx serves the built frontend from `frontend/dist` and proxies `/api/` requests to Uvicorn on port `8001`. The frontend checks the health endpoint at startup. When a user sends a message, the API validates it, serializes requests for that conversation, starts the MCP subprocess, and runs the guarded assistant. The model may answer directly or call an MCP tool for MySQL or saved Markdown data; the resulting answer is returned to the browser as JSON.

## Supporting and standalone project pieces

```mermaid
flowchart TD
    CLI[Backend/mcp_invoke.py<br/>standalone assistant CLI]
    MCP[Backend/Jaguars_DB_Invoke.py<br/>FastMCP tools]
    DB[(MySQL: jaguars_stats)]
    Snapshots[Backend Markdown snapshots]
    Tracing[Backend/phoenix_tracing.py<br/>Phoenix / OpenTelemetry setup]
    Phoenix[Phoenix collector<br/>default localhost:6006]
    Crawler[Backend/crawl_cricinfo_records.py<br/>Crawl4AI]
    Source[ESPNcricinfo records page]
    CrawlerOutput[MostRuns-records.md]
    Todo[Backend/FastAPI-Todo/todo_model_demo.py<br/>Pydantic example]
    Sandbox[sandbox/*.md<br/>reference notes]

    CLI --> MCP
    MCP --> DB
    MCP --> Snapshots
    CLI --> Tracing
    Tracing -.-> Phoenix
    Crawler --> Source
    Crawler --> CrawlerOutput
    Todo
    Sandbox
```

The CLI, crawler, and Pydantic example are separate utilities; they are not in the deployed browser-chat request path. The frontend is a React/Vite app (`frontend/src`); Vite's `/api` proxy is for local development, while production API routing is handled by Nginx. Python dependencies are declared in `pyproject.toml` and pinned in `uv.lock`; frontend dependencies and scripts are in `frontend/package.json`.

## Current architecture notes

- The API keeps its conversation-to-session map and locks in process memory. `SQLiteSession` is provided by the Agents SDK, but the application itself does not configure a shared session store. Multiple Uvicorn workers or EC2 instances would therefore need deliberate shared conversation storage and coordination.
- The MCP subprocess is started for each chat request and closed when that request completes.
- The scorecard vector store uses embedded Chroma by default (`CRICKET_CHROMA_PATH`). Set `CRICKET_CHROMA_HOST` and optionally `CRICKET_CHROMA_PORT` (default `8000`) to connect to a Chroma HTTP server instead. In AWS, use a private address and allow port 8000 only from the backend security group.
- The deployed assistant exposes only the international scorecard search tool, backed by Chroma; it does not expose the Jaguars MySQL player tools or the other local snapshot tools.
- Langfuse tracing is enabled when `LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY`, and `LANGFUSE_BASE_URL` are all set; otherwise the API logs a warning and starts without tracing.
- The MCP server reads `Backend/cricinfo-records.md` and `Backend/Most-ODI-Runs.md`. The crawler currently writes `Backend/MostRuns-records.md`; that output filename does not match either file read by the MCP tools, so running the crawler does not currently refresh those tool inputs.
- Phoenix tracing setup is explicitly called by the standalone CLI. The web API uses the Agents SDK `trace` context but does not call `setup_phoenix_tracing()` in its startup or request path.
- The current deployment described for this project uses HTTP. Add HTTPS before using the public site for real users.
- Keep `.env` on the server and out of Git. It contains runtime credentials and database connection settings.
