from dataclasses import replace
from time import monotonic
from uuid import UUID

from fastapi import APIRouter, Depends, Request
from pydantic import Field, JsonValue
from sqlalchemy import func, select

from app.api.builder import draft_for
from app.api.dependencies import Config, Db, WorkspaceAccess, WorkspaceWrite, require_mutation
from app.core.errors import ApiError
from app.core.redaction import clean, strings, text
from app.core.vault import secret_values
from app.engine.contracts import Contract, DraftGraph, Problem, validate_json
from app.models import Agent, AgentVersion, AiRecord, Workflow, WorkflowVersion
from app.repositories import executions as execution_repository
from app.schemas import WorkflowCreate, WorkflowView
from app.services import agents, ai_workflows, executions, workflows
from app.services.ai_provider import Providers, estimate
from app.services.ai_workflows import compact, redact

router = APIRouter(prefix="/workspaces/{workspace_id}", tags=["AI Studio"])
MUTATE = [Depends(require_mutation)]


class Prompt(agents.Selection):
    prompt: str = Field(min_length=4, max_length=10000)


class AgentInput(Contract):
    version: int | None = Field(default=None, ge=1)
    prompt: str = Field(min_length=1, max_length=6000)
    context: JsonValue = None


class Review(Contract):
    approved: bool


class SaveDraft(WorkflowCreate):
    graph: DraftGraph | None = None


def provider_service(request, access, db):
    return Providers(request.app.state.settings, request.app.state.redis, access.workspace_id, db)


def api_problem(error: Problem):
    status = {
        "provider_unavailable": 503,
        "provider_unreachable": 502,
        "provider_timeout": 504,
        "provider_rate_limit": 429,
        "ai_rate_limit": 429,
        "provider_error": 502,
        "provider_authentication": 502,
    }.get(error.code, 422)
    return ApiError(status, error.code, error.message)


def record_view(row):
    state = row.state or {}
    return {
        "id": row.id,
        "kind": row.kind,
        "provider": row.provider,
        "model": row.model,
        "agent_version_id": row.agent_version_id,
        "status": row.status,
        "created_at": row.created_at,
        "request": row.request_data,
        "result": row.result,
        "error": row.error,
        "input_tokens": row.input_tokens,
        "output_tokens": row.output_tokens,
        "estimated_cost": row.estimated_cost,
        "logs": state.get("logs", []),
        "pending": state.get("pending") if row.status == "approval_required" else None,
    }


def scoped_record(db, access, record_id, *, lock=False):
    statement = select(AiRecord).where(
        AiRecord.workspace_id == access.workspace_id, AiRecord.id == record_id
    )
    row = db.scalar(statement.with_for_update() if lock else statement)
    if row is None:
        raise ApiError(404, "ai_record_not_found", "AI history entry not found.")
    return row


def start_record(db, access, kind, selection, data, *, version=None):
    record = AiRecord(
        workspace_id=access.workspace_id,
        actor_id=access.user_id,
        kind=kind,
        status="running",
        provider=selection.provider,
        model=selection.model,
        request_data=data,
        agent_version_id=version,
    )
    db.add(record)
    db.commit()
    return record


def invoke(db, record, providers):
    previous = record.state or {}
    usages = list(previous.get("usage", []))

    async def complete(messages, schema, *, limit, temperature=0.15, tools=None):
        service, model = providers.resolve(record.provider, record.model)
        if len(compact(messages).encode()) > 160000:
            raise Problem("ai_context_limit", "The AI request exceeds the supported context size.")
        providers.throttle()
        started = monotonic()
        try:
            result = await service.complete(
                record.model,
                strings(messages, providers.secrets),
                schema=schema,
                limit=limit,
                temperature=temperature,
                tools=tools,
            )
        finally:
            record.provider_duration_ms = (record.provider_duration_ms or 0) + round(
                (monotonic() - started) * 1000
            )
        usages.append([result.input_tokens, result.output_tokens, estimate(result, model)])

        def total(index):
            measurements = [sample[index] for sample in usages]
            return sum(measurements) if all(value is not None for value in measurements) else None

        record.input_tokens, record.output_tokens, record.estimated_cost = (
            total(0),
            total(1),
            total(2),
        )
        record.state = {**(record.state or {}), "usage": usages}
        db.commit()
        return replace(
            result,
            value=text(result.value, providers.secrets),
            calls=tuple(strings(item, providers.secrets) for item in result.calls),
        )

    return complete


async def finish(db, row, operation):
    try:
        row.result = await operation
        row.status = "succeeded"
    except Problem as exc:
        row.status, row.error = "failed", exc.payload()
    db.commit()
    return record_view(row)


@router.get("/ai/providers")
def providers(request: Request, db: Db, access: WorkspaceAccess):
    service = provider_service(request, access, db)
    return {
        "providers": service.choices(),
        "configuration_error": service.config_error,
        "tools": agents.TOOLS,
    }


@router.post("/ai/providers/health", dependencies=MUTATE)
async def health(connection: agents.Selection, request: Request, db: Db, access: WorkspaceWrite):
    providers = provider_service(request, access, db)
    try:
        connector, _ = providers.resolve(connection.provider, connection.model)
        providers.throttle()
        available = connection.model in await connector.health()
    except Problem as exc:
        return {
            "status": "unavailable" if exc.code == "provider_unavailable" else "error",
            "error": exc.payload(),
        }
    return {"status": "healthy" if available else "unavailable", "error": None}


@router.get("/ai/history")
def history(db: Db, access: WorkspaceAccess, kind: str | None = None):
    query = select(AiRecord).where(AiRecord.workspace_id == access.workspace_id)
    if kind:
        query = query.where(AiRecord.kind == kind)
    return [
        record_view(item)
        for item in db.scalars(query.order_by(AiRecord.created_at.desc(), AiRecord.id).limit(40))
    ]


@router.get("/ai/usage")
def usage(db: Db, access: WorkspaceAccess):
    return [
        dict(row._mapping)
        for row in db.execute(
            select(
                AiRecord.provider,
                AiRecord.model,
                func.count().label("requests"),
                func.sum(AiRecord.input_tokens).label("input_tokens"),
                func.sum(AiRecord.output_tokens).label("output_tokens"),
                func.sum(AiRecord.estimated_cost).label("estimated_cost"),
                func.count(AiRecord.input_tokens).label("measured_requests"),
            )
            .where(AiRecord.workspace_id == access.workspace_id)
            .group_by(AiRecord.provider, AiRecord.model)
        )
    ]


@router.post("/ai/generate", dependencies=MUTATE)
async def generate(payload: Prompt, request: Request, db: Db, access: WorkspaceWrite):
    prompt = text(
        payload.prompt, secret_values(db, access.workspace_id, request.app.state.settings)
    )
    row = start_record(db, access, "generation", payload, {"prompt": prompt})
    return await finish(
        db,
        row,
        ai_workflows.generate(prompt, invoke(db, row, provider_service(request, access, db))),
    )


@router.post("/ai/history/{record_id}/draft", status_code=201, dependencies=MUTATE)
def save(record_id: UUID, payload: SaveDraft, db: Db, access: WorkspaceWrite, settings: Config):
    row = scoped_record(db, access, record_id)
    if row.kind != "generation" or row.status != "succeeded":
        raise ApiError(409, "proposal_required", "Choose a completed workflow proposal.")
    graph = payload.graph or DraftGraph.model_validate(row.result["graph"])
    try:
        value = graph.model_dump(mode="json")
        validate_json(value)
    except Problem as exc:
        raise api_problem(exc) from exc
    workflows.require_credential_references(value, secret_values(db, access.workspace_id, settings))
    if any(item["code"] == "unknown_node" for item in ai_workflows.check(graph)):
        raise ApiError(422, "unknown_node", "Remove unavailable node types before saving.")
    workflow = Workflow(
        workspace_id=access.workspace_id,
        created_by=access.user_id,
        name=payload.name,
        description=payload.description,
        draft_graph=value,
    )
    db.add(workflow)
    db.flush()
    workflows.record(db, workflow, access.user_id, "workflow.created")
    db.commit()
    return WorkflowView.model_validate(workflow)


@router.post("/executions/{run_id}/analyze", dependencies=MUTATE)
async def analyze(
    run_id: UUID, selection: agents.Selection, request: Request, db: Db, access: WorkspaceWrite
):
    run = executions.get_run(db, access.workspace_id, run_id)
    failed = [item for item in execution_repository.tasks(db, run.id) if item.status == "failed"][
        :15
    ]
    if not failed:
        raise ApiError(
            409, "failed_task_required", "This execution has no failed tasks to analyze."
        )
    secrets = secret_values(db, access.workspace_id, request.app.state.settings)
    failures, excerpts = [], []
    for task in failed:
        failures.append(
            {"node_id": task.node_id, "error": text((task.error or {}).get("message", ""), secrets)}
        )
        excerpts.extend(
            {"node": task.node_id, "event": log.event, "message": text(log.message, secrets)}
            for log in execution_repository.logs(db, task.id)[-5:]
        )
    graph = workflows.redact_graph(
        db.get(WorkflowVersion, run.workflow_version_id).definition, secrets
    )
    row = start_record(db, access, "diagnosis", selection, {"execution_id": str(run_id)})
    return await finish(
        db,
        row,
        ai_workflows.diagnose(
            graph,
            failures,
            excerpts,
            invoke(db, row, provider_service(request, access, db)),
        ),
    )


@router.get("/workflows/{workflow_id}/optimize")
def optimize(workflow_id: UUID, db: Db, access: WorkspaceAccess):
    graph = DraftGraph.model_validate(
        draft_for(db, workflows.get(db, access.workspace_id, workflow_id))
    )
    return ai_workflows.optimize(graph, db, access.workspace_id, workflow_id)


@router.post("/workflows/{workflow_id}/optimize", dependencies=MUTATE)
async def explain(
    workflow_id: UUID, selection: agents.Selection, request: Request, db: Db, access: WorkspaceWrite
):
    data = optimize(workflow_id, db, access)
    row = start_record(db, access, "optimization", selection, {"workflow_id": str(workflow_id)})

    async def analysis():
        complete = invoke(db, row, provider_service(request, access, db))
        result = await complete(
            [
                {
                    "role": "system",
                    "content": "Explain only the supplied deterministic findings. Do not invent performance measurements. Return JSON.",
                },
                {"role": "user", "content": redact(compact(data))},
            ],
            ai_workflows.Explanation.model_json_schema(),
            limit=1200,
        )
        return {**data, **ai_workflows.decode(result.value, ai_workflows.Explanation).model_dump()}

    return await finish(db, row, analysis())


def agent_for(db, access, agent_id, *, lock=False):
    query = select(Agent).where(Agent.id == agent_id, Agent.workspace_id == access.workspace_id)
    agent = db.scalar(query.with_for_update() if lock else query)
    if not agent:
        raise ApiError(404, "agent_not_found", "Agent not found.")
    return agent


def versions(db, agent_id, number=None):
    query = select(AgentVersion).where(AgentVersion.agent_id == agent_id)
    if number is not None:
        query = query.where(AgentVersion.number == number)
    return db.scalars(query.order_by(AgentVersion.number.desc()).limit(30)).all()


def agent_view(version):
    return {
        "id": version.agent_id,
        "version_id": version.id,
        "version": version.number,
        "spec": version.spec,
        "created_at": version.created_at,
    }


@router.get("/agents")
def list_agents(db: Db, access: WorkspaceAccess):
    latest = (
        select(AgentVersion.agent_id, func.max(AgentVersion.number).label("number"))
        .group_by(AgentVersion.agent_id)
        .subquery()
    )
    rows = db.scalars(
        select(AgentVersion)
        .join(Agent, Agent.id == AgentVersion.agent_id)
        .join(
            latest,
            (latest.c.agent_id == AgentVersion.agent_id) & (latest.c.number == AgentVersion.number),
        )
        .where(Agent.workspace_id == access.workspace_id)
        .order_by(AgentVersion.created_at.desc())
        .limit(50)
    )
    return [agent_view(item) for item in rows]


def publish_agent(db, agent, spec, number):
    row = AgentVersion(agent_id=agent.id, number=number, spec=spec.model_dump(mode="json"))
    db.add(row)
    db.commit()
    return agent_view(row)


@router.post("/agents", status_code=201, dependencies=MUTATE)
def create_agent(spec: agents.AgentSpec, db: Db, access: WorkspaceWrite):
    row = Agent(workspace_id=access.workspace_id)
    db.add(row)
    db.flush()
    return publish_agent(db, row, spec, 1)


@router.get("/agents/{agent_id}/versions")
def list_versions(agent_id: UUID, db: Db, access: WorkspaceAccess):
    agent_for(db, access, agent_id)
    return [agent_view(item) for item in versions(db, agent_id)]


@router.post("/agents/{agent_id}/versions", status_code=201, dependencies=MUTATE)
def update_agent(agent_id: UUID, spec: agents.AgentSpec, db: Db, access: WorkspaceWrite):
    row = agent_for(db, access, agent_id, lock=True)
    return publish_agent(db, row, spec, versions(db, agent_id)[0].number + 1)


async def run_agent(db, access, request, row, spec, state, *, approved=False):
    def read_workflow(workflow_id):
        try:
            graph = DraftGraph.model_validate(
                draft_for(db, workflows.get(db, access.workspace_id, workflow_id))
            )
        except ApiError as exc:
            raise Problem(
                "tool_resource_unavailable", "The workflow is unavailable in this workspace."
            ) from exc
        return {"node_types": [item.type for item in graph.nodes], "connections": len(graph.edges)}

    try:
        row.status, row.result = await agents.advance(
            spec,
            state,
            invoke(db, row, provider_service(request, access, db)),
            read_workflow,
            approved=approved,
        )
    except Problem as exc:
        row.status, row.error = "failed", exc.payload()
    row.state = {**(row.state or {}), **state}
    if row.status != "approval_required":
        row.state = {**row.state, "messages": [], "pending": None}
    db.commit()
    return record_view(row)


@router.post("/agents/{agent_id}/runs", dependencies=MUTATE)
async def start_agent(
    agent_id: UUID, payload: AgentInput, request: Request, db: Db, access: WorkspaceWrite
):
    agent_for(db, access, agent_id)
    found = versions(db, agent_id, payload.version)
    if not found:
        raise ApiError(404, "agent_version_not_found", "Agent version not found.")
    version = found[0]
    spec = agents.AgentSpec.model_validate(version.spec)
    try:
        validate_json(payload.context, limit=16000)
    except Problem as exc:
        raise api_problem(exc) from exc
    known = secret_values(db, access.workspace_id, request.app.state.settings)
    prompt = text(payload.prompt, known)
    row = start_record(
        db,
        access,
        "agent",
        spec,
        {"prompt": prompt, "agent_id": str(agent_id), "version": version.number},
        version=version.id,
    )
    return await run_agent(
        db,
        access,
        request,
        row,
        spec,
        agents.initial(spec.instructions, prompt, clean(payload.context, known)),
    )


@router.post("/ai/history/{record_id}/approval", dependencies=MUTATE)
async def approve(
    record_id: UUID, review: Review, request: Request, db: Db, access: WorkspaceWrite
):
    row = scoped_record(db, access, record_id, lock=True)
    if row.kind != "agent" or row.status != "approval_required":
        raise ApiError(409, "approval_not_pending", "This run has no pending approval.")
    if not review.approved:
        row.status = "rejected"
        row.state = {
            **row.state,
            "pending": None,
            "messages": [],
            "logs": [*row.state.get("logs", []), {"event": "tool.rejected"}],
        }
        db.commit()
        return record_view(row)
    state = {key: value for key, value in row.state.items() if key != "usage"}
    row.status = "running"
    version = db.get(AgentVersion, row.agent_version_id)
    db.commit()
    return await run_agent(
        db,
        access,
        request,
        row,
        agents.AgentSpec.model_validate(version.spec),
        state,
        approved=True,
    )
