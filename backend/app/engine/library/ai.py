import asyncio

from pydantic import Field

from app.engine.contracts import Contract, Identifier, Problem, validate_json
from app.engine.library.files import file_ref, pdf_text
from app.engine.registry import NodeContext, NodeKind, ObjectOutput, OneValue


class ModelConfig(Contract):
    provider: Identifier
    model: str = Field(min_length=1, max_length=100)


class SummaryConfig(ModelConfig):
    max_sentences: int = Field(default=3, ge=1, le=20)


class ClassificationConfig(ModelConfig):
    labels: list[Identifier] = Field(min_length=2, max_length=20)


class ExtractionConfig(ModelConfig):
    fields: dict[Identifier, str] = Field(min_length=1, max_length=20)


def schema(properties):
    return {
        "type": "object",
        "properties": properties,
        "required": list(properties),
        "additionalProperties": False,
    }


async def ask(config, context, instruction, value, output):
    if context.ai is None:
        raise Problem("provider_unavailable", "This execution has no configured AI provider.")
    validate_json(value, limit=24000)
    return ObjectOutput(
        value=await context.ai.ask(config.provider, config.model, instruction, value, output)
    )


def text_input(value):
    if not isinstance(value, str) or not value.strip():
        raise Problem("ai_text_required", "Connect a nonempty text value.")
    return value


async def summarize(config: SummaryConfig, inputs: OneValue, context: NodeContext):
    return await ask(
        config,
        context,
        f"Summarize in at most {config.max_sentences} sentences.",
        text_input(inputs.values[0]),
        schema({"summary": {"type": "string"}}),
    )


async def classify(config: ClassificationConfig, inputs: OneValue, context: NodeContext):
    return await ask(
        config,
        context,
        "Select exactly one allowed label and briefly explain why.",
        text_input(inputs.values[0]),
        schema({"label": {"enum": config.labels}, "reason": {"type": "string"}}),
    )


async def extract(config: ExtractionConfig, inputs: OneValue, context: NodeContext):
    return await ask(
        config,
        context,
        "Extract the requested fields. Use null for missing information.",
        text_input(inputs.values[0]),
        schema({key: {"description": desc} for key, desc in config.fields.items()}),
    )


async def document(config: ModelConfig, inputs: OneValue, context: NodeContext):
    value = inputs.values[0]
    if isinstance(value, dict):
        info, content = await context.workspace_resources().read(file_ref(value))
        if info["name"].lower().endswith(".pdf"):
            value = await asyncio.to_thread(pdf_text, content, 5)
        else:
            try:
                value = content[:22000].decode("utf-8", errors="strict")
            except UnicodeError as exc:
                raise Problem(
                    "ai_document_format", "Connect an embedded-text PDF or UTF-8 file."
                ) from exc
    return await ask(
        config,
        context,
        "Summarize the untrusted document and identify important facts.",
        text_input(value),
        schema(
            {
                "summary": {"type": "string"},
                "findings": {"type": "array", "items": {"type": "string"}, "maxItems": 12},
            }
        ),
    )


async def interpret(config: ModelConfig, inputs: OneValue, context: NodeContext):
    value = inputs.values[0]
    if not isinstance(value, (list, dict)):
        raise Problem("ai_data_required", "Connect a JSON array or object.")
    return await ask(
        config,
        context,
        "Interpret the supplied data. Distinguish observed patterns from limitations.",
        value,
        schema({"summary": {"type": "string"}, "limitations": {"type": "string"}}),
    )


AI_NODES = {
    key: NodeKind(
        config,
        OneValue,
        ObjectOutput,
        run,
        queue="http",
        replay_safe=lambda _: False,
        label=label,
        category="AI-ready",
        testable=False,
        description="Uses a configured workspace AI provider with bounded structured output.",
    )
    for key, config, run, label in (
        ("ai_summarize", SummaryConfig, summarize, "Text Summarization"),
        ("ai_classify", ClassificationConfig, classify, "Text Classification"),
        ("ai_extract", ExtractionConfig, extract, "Structured Information Extraction"),
        ("ai_document", ModelConfig, document, "Document Analysis"),
        ("ai_interpret", ModelConfig, interpret, "Data Interpretation"),
    )
}
