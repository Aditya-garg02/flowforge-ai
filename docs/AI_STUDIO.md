# AI Workflow Studio and Agent Studio

Workflow creation, publishing, triggers, execution, and deterministic optimization work with an empty AI configuration. Model-assisted generation, explanations, agents, and the five AI workflow nodes require a configured provider and model. A local Ollama model works without a paid key. Model support for chat, tools, schemas, and temperature varies by provider.

## Provider configuration

An operator configures the API and workers with `AI_PROVIDERS` and `AI_CREDENTIALS`. For Compose, place each JSON value on one line inside single quotes in the ignored `.env`, then recreate the API and worker services. URLs are trusted deployment configuration. Workflow authors select an approved provider ID and model name. Omit `workspaces` to expose an entry to all workspaces served by the deployment, or list the intended workspace UUIDs.

```json
[
  {
    "id": "local",
    "kind": "ollama",
    "base_url": "http://host.docker.internal:11434",
    "models": [{"name": "<installed-model>"}],
    "timeout": 45,
    "stream": true
  },
  {
    "id": "openai",
    "kind": "openai",
    "base_url": "https://api.openai.com/v1",
    "credential": "openai-service",
    "models": [{"name": "<enabled-model>", "input_price": 0.0, "output_price": 0.0}]
  }
]
```

Set `AI_CREDENTIALS` to a mapping from alias to secret, for example `{"openai-service":"<operator-managed-key>"}`. OpenAI-compatible entries require a credential. Ollama supports unauthenticated local configuration and optional bearer credentials for a protected deployment. Replace illustrative prices with the operator’s USD-per-million-token estimates or omit them. Usage comes from reported provider token counters. Cost estimates remain unavailable when either a price or counter is missing.

The API consumes SSE or NDJSON when using configured provider streams and waits for a complete validated result before offering it to the user. Native Ollama schemas and OpenAI-compatible JSON mode are followed by local output validation. Tool calls use bounded non-streaming requests. For OpenAI-compatible services that require it, set a model’s `token_parameter` to `max_tokens` or `temperature_supported` to false. The provider health action checks the selected model via the configured service. Unconfigured models, authentication errors, rate limit errors, timeouts, and invalid responses have distinct states. [Ollama chat](https://docs.ollama.com/api/chat) · [Ollama tool calls](https://docs.ollama.com/capabilities/tool-calling) · [OpenAI Chat Completions](https://developers.openai.com/api/reference/resources/chat/subresources/completions/methods/create)

## Workflow proposals and diagnosis

In **AI Workflow Studio**, select a model and describe the workflow. FlowForge supplies registered contracts, parses the generated graph with Pydantic, checks missing configuration and cycles, and allows one bounded repair attempt. Review the JSON, assumptions, estimated node and edge counts, and issues. Saving creates an unpublished workspace draft. Publish and run through the builder after reviewing its settings. Schedules described in proposals still require deployment.

Use **Analyze failure** from a failed execution to request hypotheses, configuration suggestions, and a diff. It sends a selected subset of error details, redacted log excerpts, and the published definition to the selected provider. A diff may change validated configuration fields in existing failed nodes. It is an advisory artifact. In the builder, **Optimize** reports graph layers, transitive dependencies, identity transformations, repeated GET settings, retry policy, and measured task duration samples. An optional AI explanation receives the deterministic findings.

## Agents

Agent Studio publishes immutable versions with model, instructions, temperature, tool allowlist, JSON output schema, and limits. Run a selected version with an explicit prompt and optional JSON context. The built-in tools read a JSON Pointer from inline data or summarize one workflow in the same workspace. The workflow tool requires explicit approval. The agent can require approval for all tools. The approval screen shows the exact tool and arguments. Approving resumes the persisted session, and denying ends it.

Tool results travel as untrusted data. Tool names and arguments must match the registry and version’s allowlist. Agents have no shell, arbitrary SQL, outbound website retrieval, workflow write access, execution control, or communications tool. Context, output, tool count, total token budget, and execution time are bounded. The agent history records tool decisions and usage, and completed runs discard their working conversation context. Avoid including secrets in prompts or user-supplied context.

Workflow nodes support text summarization, classification, information extraction, document analysis, and data interpretation. They use configured providers with local schema validation and do not invoke tools. Model calls can incur cost, so an interrupted node is treated as non-replayable once it starts. Use the document node with embedded-text PDF or UTF-8 files, or supply plain text directly.

To run the opt-in Ollama check, set `FLOWFORGE_TEST_OLLAMA=1`, `FLOWFORGE_OLLAMA_MODEL` to an installed model, and optionally `FLOWFORGE_OLLAMA_ENDPOINT`. Run `pytest -q tests/test_ai_studio.py` from the backend directory. Mocked tests run without an external provider.
