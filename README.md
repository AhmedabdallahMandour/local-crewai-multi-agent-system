# CrewAI Multi-Agent Manager with Ollama

CrewFlow turns a software feature request into a structured technical brief. It includes a responsive web UI, live agent-progress visualization, a FastAPI REST API, sequential CrewAI agents, and local inference through Ollama.

## Features

- Prompt composer with validation and keyboard shortcut
- Live workflow nodes with waiting, running, completed, and failed states
- Five sequential AI stages: requirements, architecture, database, review, and synthesis
- Real-time browser updates using Server-Sent Events (SSE)
- Rendered Markdown output with copy and download actions
- Synchronous REST endpoint for scripts, Postman, and other API clients
- Local inference using `llama3.2:3b` by default
- Docker Compose setup with automatic model download
- Serialized execution for reliable use with resource-constrained local models

## Workflow

Each stage receives the feature request and the output of the relevant earlier stages. This explicit sequence makes the status shown in the UI match the work running on the server.

```mermaid
flowchart LR
    User["Feature request"] --> Requirements["1. Requirements Analyst"]
    Requirements --> Architecture["2. Software Architect"]
    Architecture --> Database["3. Database Designer"]
    Database --> Review["4. Technical Reviewer"]
    Review --> Manager["5. Engineering Manager"]
    Manager --> Brief["Final Markdown brief"]
```

| Stage | Responsibility |
|---|---|
| Requirements Analyst | Extract actors, functional requirements, rules, assumptions, and open questions |
| Software Architect | Define components, responsibilities, APIs, and request/data flow |
| Database Designer | Propose PostgreSQL entities, relationships, constraints, and indexes |
| Technical Reviewer | Identify gaps, contradictions, security risks, and overengineering |
| Engineering Manager | Resolve findings and synthesize the final technical brief |

## System architecture

```mermaid
flowchart TB
    Browser["Web UI"] -->|"POST /api/runs"| API["FastAPI"]
    API -->|"run_id"| Browser
    API --> Worker["Background workflow thread"]
    Worker --> Lock["Execution lock"]
    Lock --> Crew["Sequential CrewAI stages"]
    Crew <--> Ollama["Ollama / local model"]
    Worker --> Events["In-memory event queue"]
    Events -->|"GET /api/runs/{run_id}/events"| Browser
    Client["API client"] -->|"POST /runs"| API
```

The web UI uses the asynchronous endpoints so it can display progress. `POST /runs` remains available as a blocking endpoint for API clients that only need the final result.

### Request lifecycle

```mermaid
sequenceDiagram
    autonumber
    actor User
    participant UI as Web UI
    participant API as FastAPI
    participant Events as SSE Stream
    participant Lock as Execution Lock
    participant RA as Requirements Analyst
    participant SA as Software Architect
    participant DB as Database Designer
    participant TR as Technical Reviewer
    participant Manager as Engineering Manager
    participant LLM as Ollama

    User->>UI: Enter feature request
    UI->>API: POST /api/runs
    API->>API: Validate length (10–10,000)
    API-->>UI: 202 { run_id }
    UI->>Events: GET /api/runs/{run_id}/events
    API->>Lock: Wait for execution slot

    API->>Events: requirements: running
    Lock->>RA: Analyze requirements
    RA->>LLM: Generate analysis
    LLM-->>RA: Requirements result
    RA-->>Lock: Return result
    API->>Events: requirements: completed

    API->>Events: architecture: running
    Lock->>SA: Design architecture
    SA->>LLM: Generate design
    LLM-->>SA: Architecture result
    SA-->>Lock: Return result
    API->>Events: architecture: completed

    API->>Events: database: running
    Lock->>DB: Design PostgreSQL model
    DB->>LLM: Generate schema proposal
    LLM-->>DB: Database result
    DB-->>Lock: Return result
    API->>Events: database: completed

    API->>Events: review: running
    Lock->>TR: Review complete proposal
    TR->>LLM: Generate review
    LLM-->>TR: Review findings
    TR-->>Lock: Return findings
    API->>Events: review: completed

    API->>Events: manager: running
    Lock->>Manager: Synthesize specialist outputs
    Manager->>LLM: Generate final brief
    LLM-->>Manager: Markdown brief
    Manager-->>Lock: Complete and release
    API->>Events: manager: completed
    Events-->>UI: result + done
    UI-->>User: Render technical brief
```

### Synchronous API lifecycle

Clients that do not need progress events can use `POST /runs`. FastAPI validates the request, waits for the execution lock, runs the same five stages, and returns the final Markdown brief in a single response. The connection stays open until all stages finish.

## Prerequisites

- Docker Engine 24 or newer
- Docker Compose v2
- At least 4 GB of available memory; more may improve model performance

No host installation of Python, CrewAI, or Ollama is required.

## Quick start

1. Clone the repository and enter its directory.

2. Optionally create a `.env` file to choose another Ollama model:

   ```env
   OLLAMA_MODEL=llama3.2:3b
   ```

3. Build and start the services:

   ```bash
   docker compose up --build
   ```

The first startup can take several minutes while Docker downloads the images and Ollama pulls the configured model.

Open the application at <http://localhost:8000>. Enter a feature request of at least 10 characters and select **Run workflow**. You can also use `Ctrl+Enter` or `Cmd+Enter`.

## Web interface

The UI shows each agent as a workflow node:

- **Waiting:** the stage has not started.
- **Running:** the agent is currently processing the request.
- **Done:** the stage completed successfully.
- **Failed:** execution stopped at this stage.

After manager synthesis finishes, the UI renders the final brief and lets the user copy it or download it as `technical-brief.md`.

### UI layout

The application is organized into three main areas:

1. **Prompt composer** — accepts the feature description, displays the character count, and prevents submission until the minimum length is reached.
2. **Agent pipeline** — visualizes the five workflow nodes and highlights the stage that is currently using the model.
3. **Technical brief** — renders the final Markdown response and exposes copy and download actions.

The layout is responsive. On wide screens, the agents appear as a horizontal pipeline. On smaller screens, the same workflow becomes vertical so node labels and statuses remain readable.

### UI workflow states

| State | Visual behavior | Meaning |
|---|---|---|
| Waiting | Neutral node and connector | The stage has not started |
| Running | Purple highlight and pulse animation | The agent is currently working |
| Done | Green node and completed connector | The stage returned its output |
| Failed | Red node and error message | Execution stopped during this stage |

The activity bar below the pipeline also describes the current work, for example, `Software Architect is designing components and data flow…`.

## API reference

Base URL: `http://localhost:8000`

### Health check

```http
GET /health
```

```bash
curl --fail http://localhost:8000/health
```

Example response:

```json
{
  "status": "ok",
  "model": "llama3.2:3b"
}
```

### Start an asynchronous workflow

This is the endpoint used by the web interface.

```http
POST /api/runs
Content-Type: application/json
```

```bash
curl --request POST http://localhost:8000/api/runs \
  --header "Content-Type: application/json" \
  --data '{
    "feature_request": "Design a task management system with team workspaces, priorities, deadlines, and activity history."
  }'
```

The server responds immediately with HTTP `202 Accepted`:

```json
{
  "run_id": "571e51cddab643ccae710781351a21de"
}
```

### Stream workflow events

Connect to the event stream using the identifier returned above:

```http
GET /api/runs/{run_id}/events
Accept: text/event-stream
```

```bash
curl --no-buffer \
  http://localhost:8000/api/runs/571e51cddab643ccae710781351a21de/events
```

Example events:

```text
data: {"type":"status","node":"requirements","status":"running"}

data: {"type":"status","node":"requirements","status":"completed","summary":"..."}

data: {"type":"result","result":"# Technical Brief\n..."}

data: {"type":"done"}
```

Possible event types are:

| Type | Purpose |
|---|---|
| `status` | Reports a node transition to `running` or `completed` |
| `result` | Contains the final Markdown technical brief |
| `error` | Contains the workflow failure message |
| `done` | Closes the event stream |

### Run a synchronous workflow

Use this endpoint when the client should wait for the final result in one HTTP request.

```http
POST /runs
Content-Type: application/json
```

```bash
curl --request POST http://localhost:8000/runs \
  --header "Content-Type: application/json" \
  --data '{
    "feature_request": "Design a notification service with templates, retries, and delivery tracking."
  }'
```

Example response:

```json
{
  "feature_request": "Design a notification service with templates, retries, and delivery tracking.",
  "result": "# Technical Brief\n..."
}
```

The `feature_request` field accepts between 10 and 10,000 characters. Generated wording can vary between runs.

### Interactive API documentation

- Swagger UI: <http://localhost:8000/docs>
- ReDoc: <http://localhost:8000/redoc>
- OpenAPI schema: <http://localhost:8000/openapi.json>

## Configuration

| Variable | Default | Description |
|---|---|---|
| `OLLAMA_MODEL` | `llama3.2:3b` | Model pulled at startup and used by every agent |
| `OLLAMA_BASE_URL` | `http://ollama:11434` | Ollama URL used by the FastAPI container |

After changing the model, rebuild and restart the stack:

```bash
docker compose up --build
```

## Project structure

```text
.
├── app/
│   ├── main.py              # FastAPI routes, SSE jobs, and CrewAI workflow
│   └── static/
│       ├── index.html       # Web application structure
│       ├── styles.css       # Responsive workflow UI
│       └── app.js           # Form, event stream, node states, and result actions
├── Dockerfile               # FastAPI/CrewAI container image
├── docker-compose.yml       # API, Ollama, and model-pull services
├── requirements.txt         # Python dependencies
└── README.md
```

## Test cases

Run these cases after the containers are healthy. Assertions should focus on status codes, event order, response shape, and required report sections rather than exact generated prose.

| ID | Scenario | Input | Expected result |
|---|---|---|---|
| TC-01 | Load web interface | `GET /` | `200`; prompt composer and five workflow nodes are visible |
| TC-02 | Health endpoint | `GET /health` | `200`; body contains `status: ok` and the configured model |
| TC-03 | Valid synchronous request | `POST /runs` with a descriptive request | `200`; response echoes the request and contains a non-empty `result` |
| TC-04 | Valid asynchronous request | `POST /api/runs` with a descriptive request | `202`; response contains a non-empty `run_id` |
| TC-05 | Live event stream | Connect to the returned events URL | Nodes emit `running` then `completed` in workflow order, followed by `result` and `done` |
| TC-06 | Minimum valid length | `feature_request: "1234567890"` | Validation succeeds and workflow execution begins |
| TC-07 | Request too short | `feature_request: "short"` | `422 Unprocessable Entity` with a minimum-length validation error |
| TC-08 | Missing required field | `{}` | `422 Unprocessable Entity` identifying `feature_request` as required |
| TC-09 | Invalid JSON | Malformed request body | `422` JSON validation error |
| TC-10 | Unknown run | `GET /api/runs/unknown/events` | `404 Run not found` |
| TC-11 | Ollama unavailable | Stop Ollama, then start a run | Synchronous API returns `500`; async stream emits `error` then `done` |
| TC-12 | Concurrent requests | Submit two valid requests together | Both are processed serially; only one workflow uses the model at a time |
| TC-13 | Copy result | Select **Copy** after completion | Markdown is copied to the clipboard |
| TC-14 | Download result | Select **Download .md** | Browser downloads `technical-brief.md` |

### Executable smoke tests

Check service health:

```bash
curl --silent --fail http://localhost:8000/health
```

Submit a valid synchronous request:

```bash
curl --silent --fail \
  --request POST http://localhost:8000/runs \
  --header "Content-Type: application/json" \
  --data '{"feature_request":"Design a notification service with templates, retries, and delivery tracking."}'
```

Start an asynchronous run:

```bash
curl --silent \
  --request POST http://localhost:8000/api/runs \
  --header "Content-Type: application/json" \
  --data '{"feature_request":"Design an audit log service with filtering, retention, and exports."}'
```

Confirm request validation returns HTTP `422`:

```bash
curl --silent \
  --output /tmp/crewai-validation-response.json \
  --write-out "%{http_code}\n" \
  --request POST http://localhost:8000/runs \
  --header "Content-Type: application/json" \
  --data '{"feature_request":"short"}'
```

Confirm a missing field also returns HTTP `422`:

```bash
curl --silent \
  --output /tmp/crewai-missing-field-response.json \
  --write-out "%{http_code}\n" \
  --request POST http://localhost:8000/runs \
  --header "Content-Type: application/json" \
  --data '{}'
```

## Operations

```bash
# Inspect service status
docker compose ps

# Follow application logs
docker compose logs --follow crewai-api

# Follow Ollama logs
docker compose logs --follow ollama

# Stop services and preserve the downloaded model
docker compose down
```

To also delete the downloaded model volume, run `docker compose down --volumes`. The model will need to be downloaded again on the next startup.

## Limitations

- Runs are serialized by an in-process lock. This improves local-model reliability but limits throughput.
- Asynchronous jobs and events are kept in memory; restarting the API loses active runs.
- The SSE stream is intended for one live consumer and completed jobs are removed after the stream closes.
- The application currently has no authentication, rate limiting, durable job queue, or result persistence.
- Do not expose it directly to an untrusted network without adding the appropriate production controls.
- AI-generated technical designs should be reviewed before production use.

## License

No license file is currently included. Add one before distributing or reusing the project outside its intended environment.
