import json
import os
import uuid
from pathlib import Path
from queue import Empty, Queue
from threading import Lock, Thread
from typing import Any

from crewai import Agent, Crew, LLM, Process, Task
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field


BASE_DIR = Path(__file__).resolve().parent

app = FastAPI(
    title="CrewAI Dynamic Manager",
    version="2.0.0",
    description="Run and watch a manager and four specialist agents.",
)
app.mount("/static", StaticFiles(directory=BASE_DIR / "static"), name="static")

# Small local models are much more reliable when only one workflow runs at once.
crew_execution_lock = Lock()
jobs_lock = Lock()
jobs: dict[str, Queue[dict[str, Any]]] = {}


class CrewRunRequest(BaseModel):
    feature_request: str = Field(min_length=10, max_length=10_000)


class CrewRunResponse(BaseModel):
    feature_request: str
    result: str


class AsyncRunResponse(BaseModel):
    run_id: str


def create_llm() -> LLM:
    return LLM(
        model=f"ollama/{os.getenv('OLLAMA_MODEL', 'llama3.2:3b')}",
        base_url=os.getenv("OLLAMA_BASE_URL", "http://ollama:11434"),
        temperature=0.2,
    )


def create_agents(llm: LLM) -> dict[str, Agent]:
    common = {
        "llm": llm,
        "allow_delegation": False,
        "verbose": True,
        "max_iter": 3,
        "max_execution_time": 600,
    }
    return {
        "requirements": Agent(
            role="Requirements Analyst",
            goal="Extract testable requirements, actors, rules, assumptions, and open questions.",
            backstory="You turn product ideas into precise and testable requirements.",
            **common,
        ),
        "architecture": Agent(
            role="Software Architect",
            goal="Define maintainable components, APIs, responsibilities, and data flow.",
            backstory="You design practical backend systems without unnecessary complexity.",
            **common,
        ),
        "database": Agent(
            role="Database Designer",
            goal="Design PostgreSQL entities, relationships, constraints, and indexes.",
            backstory="You specialize in relational modeling and strong data integrity.",
            **common,
        ),
        "review": Agent(
            role="Technical Reviewer",
            goal="Find gaps, contradictions, security risks, and overengineering.",
            backstory="You are a strict senior reviewer who improves technical proposals.",
            **common,
        ),
        "manager": Agent(
            role="Engineering Manager",
            goal="Synthesize specialist work into one coherent technical brief.",
            backstory="You produce concise, implementation-ready engineering plans.",
            **common,
        ),
    }


STAGES = (
    (
        "requirements",
        "Analyze this feature request. Return functional requirements, actors, rules, "
        "assumptions, and open questions.\n\nFeature request:\n{feature_request}",
        "A structured requirements analysis in Markdown.",
    ),
    (
        "architecture",
        "Design the architecture for the feature using the request and requirements below. "
        "Cover components, responsibilities, APIs, and request/data flow.\n\n"
        "Feature request:\n{feature_request}\n\nRequirements:\n{requirements}",
        "A practical architecture proposal in Markdown.",
    ),
    (
        "database",
        "Design the PostgreSQL data model using the material below. Cover entities, fields, "
        "relationships, constraints, and indexes.\n\nFeature request:\n{feature_request}\n\n"
        "Requirements:\n{requirements}\n\nArchitecture:\n{architecture}",
        "A complete relational data model in Markdown.",
    ),
    (
        "review",
        "Review the complete proposal below. Identify missing requirements, contradictions, "
        "security issues, and overengineering, then give actionable corrections.\n\n"
        "Feature request:\n{feature_request}\n\nRequirements:\n{requirements}\n\n"
        "Architecture:\n{architecture}\n\nDatabase:\n{database}",
        "A strict technical review with actionable recommendations in Markdown.",
    ),
    (
        "manager",
        "Create one final implementation-ready Markdown technical brief from all specialist "
        "work below. Include functional requirements; assumptions and open questions; "
        "architecture and responsibilities; request/data flow; database entities and "
        "relationships; constraints and indexes; review findings and final recommendations. "
        "Resolve conflicts using the review.\n\nFeature request:\n{feature_request}\n\n"
        "Requirements:\n{requirements}\n\nArchitecture:\n{architecture}\n\n"
        "Database:\n{database}\n\nReview:\n{review}",
        "One complete, coherent Markdown technical brief.",
    ),
)


def run_stage(agent: Agent, description: str, expected_output: str) -> str:
    task = Task(description=description, expected_output=expected_output, agent=agent)
    output = Crew(
        agents=[agent], tasks=[task], process=Process.sequential, verbose=True
    ).kickoff()
    return output.raw


def execute_workflow(feature_request: str, emit=lambda event: None) -> str:
    agents = create_agents(create_llm())
    context = {"feature_request": feature_request}

    with crew_execution_lock:
        for node, prompt, expected_output in STAGES:
            emit({"type": "status", "node": node, "status": "running"})
            result = run_stage(agents[node], prompt.format(**context), expected_output)
            context[node] = result
            event = {"type": "status", "node": node, "status": "completed"}
            if node != "manager":
                event["summary"] = result
            emit(event)

    return context["manager"]


def run_in_background(run_id: str, feature_request: str) -> None:
    queue = jobs[run_id]
    try:
        result = execute_workflow(feature_request, queue.put)
        queue.put({"type": "result", "result": result})
    except Exception as exc:
        queue.put({"type": "error", "message": str(exc)})
    finally:
        queue.put({"type": "done"})


@app.get("/", include_in_schema=False)
def index() -> FileResponse:
    return FileResponse(BASE_DIR / "static" / "index.html")


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok", "model": os.getenv("OLLAMA_MODEL", "llama3.2:3b")}


@app.post("/runs", response_model=CrewRunResponse)
def run_crew(payload: CrewRunRequest) -> CrewRunResponse:
    try:
        result = execute_workflow(payload.feature_request)
        return CrewRunResponse(feature_request=payload.feature_request, result=result)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Crew execution failed: {exc}") from exc


@app.post("/api/runs", response_model=AsyncRunResponse, status_code=202)
def start_run(payload: CrewRunRequest) -> AsyncRunResponse:
    run_id = uuid.uuid4().hex
    with jobs_lock:
        jobs[run_id] = Queue()
    Thread(target=run_in_background, args=(run_id, payload.feature_request), daemon=True).start()
    return AsyncRunResponse(run_id=run_id)


@app.get("/api/runs/{run_id}/events")
def stream_run(run_id: str) -> StreamingResponse:
    with jobs_lock:
        queue = jobs.get(run_id)
    if queue is None:
        raise HTTPException(status_code=404, detail="Run not found")

    def events():
        try:
            while True:
                try:
                    event = queue.get(timeout=15)
                except Empty:
                    yield ": keep-alive\n\n"
                    continue
                yield f"data: {json.dumps(event)}\n\n"
                if event["type"] == "done":
                    break
        finally:
            with jobs_lock:
                jobs.pop(run_id, None)

    return StreamingResponse(
        events(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
