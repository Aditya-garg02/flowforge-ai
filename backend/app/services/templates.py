from dataclasses import dataclass

from app.engine.contracts import Definition
from app.engine.graph import compile_graph
from app.engine.nodes import BUILTINS


@dataclass(frozen=True)
class Template:
    slug: str
    name: str
    category: str
    description: str
    credentials: tuple[str, ...]
    setup: str
    sample: dict
    graph: Definition


def node(id, type, **config):
    return {"id": id, "type": type, "config": config}


def edge(source, target, **options):
    return {"source": source, "target": target, **options}


def workflow(nodes, edges=None, *, inputs=None, outputs=None):
    if edges is None:
        edges = [
            edge(source["id"], target["id"])
            for source, target in zip(nodes, nodes[1:], strict=False)
        ]
    graph = Definition.model_validate(
        {
            "nodes": nodes,
            "edges": edges,
            "input_schema": inputs or {},
            "output_schema": outputs or {},
        }
    )
    compile_graph(graph, BUILTINS)
    return graph


def field(type, **options):
    return {"type": type, **options}


def manual():
    return node("start", "manual_trigger")


def pick(id, name):
    return node(id, "json_transform", path="/" + name)


def database():
    return node(
        "query", "postgres_query", credential="reports_db", table="sales", columns=["amount"]
    )


TEMPLATES = (
    Template(
        "daily-sales-report",
        "Daily sales report",
        "Reporting",
        "Read a sales table on a schedule and generate a PDF artifact.",
        ("PostgreSQL connection alias reports_db",),
        "Configure the table and columns. Publish and deploy the schedule. For a daily 09:00 run, use 0 9 * * * in your time zone.",
        {},
        workflow(
            [
                node("timer", "schedule_trigger", interval_seconds=86400),
                database(),
                node("join", "merge"),
                pick("rows", "1"),
                node("report", "pdf_generate", name="daily-sales", title="Daily sales"),
            ],
            [
                edge("timer", "join"),
                edge("query", "join"),
                edge("join", "rows"),
                edge("rows", "report"),
            ],
            outputs={"report": field("object", node="report")},
        ),
    ),
    Template(
        "website-uptime",
        "Website uptime monitoring",
        "Operations",
        "Check an HTTPS endpoint on a schedule and retain the HTTP status.",
        (),
        "Replace example.com with an approved HTTPS endpoint and ask the operator to allow the hostname. Publish and deploy timer.",
        {},
        workflow(
            [
                node("timer", "schedule_trigger", interval_seconds=300),
                node("check", "http_get", url="https://example.com", response_format="text"),
                node("join", "merge"),
            ],
            [edge("timer", "join"), edge("check", "join", port="status")],
            outputs={"status": field("number", node="check", port="status")},
        ),
    ),
    Template(
        "github-event-notification",
        "GitHub event notification",
        "Operations",
        "Route a signed GitHub pull request webhook to a Slack incoming webhook.",
        ("GitHub signing secret alias github_hook", "Slack incoming webhook alias alerts"),
        'Deploy the webhook as POST with github_hook and request mapping {"action":"/body/action","repository":"/body/repository/full_name"}. Subscribe to pull request events in GitHub.',
        {"action": "opened", "repository": "team/project"},
        workflow(
            [
                node("hook", "webhook_trigger"),
                node("message", "json_transform", operation="stringify"),
                node("notify", "slack_webhook", credential="alerts", message="GitHub event"),
            ],
            inputs={"action": field("string"), "repository": field("string")},
        ),
    ),
    Template(
        "document-extraction",
        "Document extraction pipeline",
        "Documents",
        "Extract embedded text from a PDF uploaded to the workspace.",
        (),
        "Upload a text-based PDF. Supply the reference including its file ID.",
        {"document": {"file_id": "<uploaded PDF UUID>"}},
        workflow(
            [
                manual(),
                pick("document", "document"),
                node("extract", "pdf_extract", pages=5),
            ],
            inputs={"document": field("object")},
            outputs={"text": field("string", node="extract")},
        ),
    ),
    Template(
        "ai-summarization",
        "AI text summarization",
        "AI",
        "Summarize an input passage with a selected model.",
        ("Configured AI provider",),
        "Select a configured provider alias and replace configure-me with an available model name.",
        {"text": "A small team shipped a reporting workflow after testing its inputs."},
        workflow(
            [
                manual(),
                pick("text", "text"),
                node(
                    "summary",
                    "ai_summarize",
                    provider="local",
                    model="configure-me",
                    max_sentences=3,
                ),
            ],
            inputs={"text": field("string")},
            outputs={"summary": field("object", node="summary")},
        ),
    ),
    Template(
        "customer-feedback",
        "Customer feedback classification",
        "AI",
        "Classify feedback using an explicit set of allowed labels.",
        ("Configured AI provider",),
        "Select a configured provider and model. Adjust allowed labels in the inspector.",
        {"text": "I would like to export the report to CSV."},
        workflow(
            [
                manual(),
                pick("feedback", "text"),
                node(
                    "classify",
                    "ai_classify",
                    provider="local",
                    model="configure-me",
                    labels=["question", "feature", "complaint", "praise"],
                ),
            ],
            inputs={"text": field("string")},
            outputs={"classification": field("object", node="classify")},
        ),
    ),
    Template(
        "csv-data-cleaning",
        "CSV data cleaning",
        "Data",
        "Drop rows with missing or empty email values and save a clean CSV.",
        (),
        "Upload a UTF-8 CSV with an email column and supply the workspace file reference.",
        {"file": {"file_id": "<uploaded CSV UUID>"}},
        workflow(
            [
                manual(),
                pick("file", "file"),
                node("rows", "csv_reader"),
                node("filter", "filter", path="/email", operator="ne", value=""),
                node("csv", "csv_generate", name="cleaned-data"),
            ],
            inputs={"file": field("object")},
            outputs={"export": field("object", node="csv")},
        ),
    ),
    Template(
        "database-export",
        "Database export",
        "Data",
        "Run a parameterized, read-only query and export its rows as CSV.",
        ("PostgreSQL connection alias reports_db",),
        "Configure the connection, permitted table, and column list.",
        {},
        workflow(
            [database(), node("csv", "csv_generate", name="database-export")],
            outputs={"export": field("object", node="csv")},
        ),
    ),
    Template(
        "automated-pdf-report",
        "Automated PDF reporting",
        "Documents",
        "Render supplied report data to a PDF whenever the schedule runs.",
        (),
        "Publish and deploy the schedule with the report input below. Edit the PDF title in the inspector.",
        {"content": "Weekly operations report"},
        workflow(
            [
                node("timer", "schedule_trigger", interval_seconds=3600),
                pick("content", "content"),
                node("report", "pdf_generate", name="operations-report", title="Operations report"),
            ],
            inputs={"content": field("string")},
            outputs={"report": field("object", node="report")},
        ),
    ),
    Template(
        "api-data-sync",
        "API data synchronization",
        "Data",
        "Read source JSON and wait for approval before sending it to a destination.",
        ("REST source alias source_api", "REST destination alias target_api"),
        "Configure the source and destination base URLs and routes. An owner, admin, or operator must approve the outgoing write.",
        {},
        workflow(
            [
                node("source", "rest_request", credential="source_api", path="/records"),
                node(
                    "review",
                    "human_approval",
                    prompt="Approve sending the source records to the configured destination.",
                ),
                node(
                    "target",
                    "rest_request",
                    credential="target_api",
                    path="/records",
                    method="POST",
                ),
            ],
            outputs={"status": field("number", node="target", port="status")},
        ),
    ),
    Template(
        "data-aggregation",
        "Data aggregation",
        "Data",
        "Sum an array of numeric values and return the result.",
        (),
        "Run the workflow with an array of numbers.",
        {"values": [4, 6, 10]},
        workflow(
            [
                manual(),
                pick("values", "values"),
                node("total", "aggregate", operation="sum"),
            ],
            inputs={"values": field("array")},
            outputs={"total": field("number", node="total")},
        ),
    ),
    Template(
        "conditional-alerting",
        "Conditional alerting",
        "Operations",
        "Send an alert to Discord only when the input is marked critical.",
        ("Discord webhook alias incidents",),
        "Configure the Discord connection. Set critical to true to send the supplied message.",
        {"critical": False, "message": "Review the incident status."},
        workflow(
            [
                manual(),
                node("check", "conditional", path="/critical", operator="eq", value=True),
                pick("message", "message"),
                node("send", "discord_webhook", credential="incidents", message="Critical event"),
            ],
            [edge("start", "check"), edge("check", "message", when=True), edge("message", "send")],
            inputs={"critical": field("boolean"), "message": field("string")},
        ),
    ),
)
