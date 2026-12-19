from collections import deque
from dataclasses import dataclass

from pydantic import JsonValue, ValidationError

from app.engine.contracts import Contract, Definition, Edge, NodeSpec, Problem, validate_json
from app.engine.registry import BranchOutput, NodeKind, SwitchOutput


@dataclass(frozen=True)
class CompiledNode:
    spec: NodeSpec
    kind: NodeKind
    config: Contract


@dataclass(frozen=True)
class Graph:
    definition: Definition
    nodes: dict[str, CompiledNode]
    inbound: dict[str, list[Edge]]
    outbound: dict[str, list[Edge]]
    order: tuple[str, ...]


def dependency_values(
    graph: Graph, node: str, outputs: dict[str, dict[str, JsonValue]]
) -> list[JsonValue]:
    values: list[JsonValue] = []
    for edge in graph.inbound[node]:
        if (output := outputs.get(edge.source)) is not None and (
            edge.when is None
            or (type(edge.when) is bool and output.get("matched") is edge.when)
            or (isinstance(edge.when, str) and output.get("branch") == edge.when)
        ):
            values.append(output[edge.port])
    return values


def cycle_path(outbound: dict[str, list[Edge]]) -> list[str]:
    visited: set[str] = set()
    positions: dict[str, int] = {}
    path: list[str] = []

    def visit(node: str) -> list[str]:
        visited.add(node)
        positions[node] = len(path)
        path.append(node)
        for edge in outbound[node]:
            if edge.target in positions:
                return [*path[positions[edge.target] :], edge.target]
            if edge.target not in visited and (cycle := visit(edge.target)):
                return cycle
        path.pop()
        del positions[node]
        return []

    for node in outbound:
        if node not in visited and (cycle := visit(node)):
            return cycle
    return []


def topological_order(
    inbound: dict[str, list[Edge]], outbound: dict[str, list[Edge]]
) -> tuple[str, ...]:
    degree = {node: len(edges) for node, edges in inbound.items()}
    roots = deque(node for node, count in degree.items() if count == 0)
    order = []
    while roots:
        node = roots.popleft()
        order.append(node)
        for edge in outbound[node]:
            degree[edge.target] -= 1
            if degree[edge.target] == 0:
                roots.append(edge.target)
    if len(order) != len(degree):
        cycle = cycle_path(outbound)
        raise Problem("cycle", f"Circular dependency: {' → '.join(cycle)}.", nodes=tuple(cycle))
    return tuple(order)


def ensure_connected(
    inbound: dict[str, list[Edge]], outbound: dict[str, list[Edge]], root: str
) -> None:
    visited = {root}
    pending = [root]
    while pending:
        node = pending.pop()
        for adjacent in [
            *(edge.source for edge in inbound[node]),
            *(edge.target for edge in outbound[node]),
        ]:
            if adjacent not in visited:
                visited.add(adjacent)
                pending.append(adjacent)
    if len(visited) != len(inbound):
        missing = next(node for node in inbound if node not in visited)
        raise Problem(
            "disconnected_graph",
            f"Node '{missing}' is in a disconnected component.",
            nodes=(missing,),
        )


def compile_graph(definition: Definition, registry: dict[str, NodeKind]) -> Graph:
    validate_json(definition.model_dump(mode="json"))
    nodes: dict[str, CompiledNode] = {}
    for spec in definition.nodes:
        if spec.id in nodes:
            raise Problem(
                "duplicate_node", f"Node '{spec.id}' is declared more than once.", nodes=(spec.id,)
            )
        if (kind := registry.get(spec.type)) is None:
            raise Problem(
                "unknown_node",
                f"Node '{spec.id}' uses an unknown node type '{spec.type}'.",
                nodes=(spec.id,),
            )
        if not kind.enabled:
            raise Problem("node_disabled", f"{kind.label} is currently disabled.", nodes=(spec.id,))
        try:
            nodes[spec.id] = CompiledNode(
                spec, kind, kind.config_schema.model_validate(spec.config)
            )
        except ValidationError as exc:
            issue = exc.errors(include_input=False, include_context=False, include_url=False)[0]
            field = ".".join(map(str, issue["loc"])) or "settings"
            raise Problem(
                "invalid_node_config",
                f"Node '{spec.id}', {field}: {issue['msg']}.",
                nodes=(spec.id,),
            ) from exc

    inbound: dict[str, list[Edge]] = {node: [] for node in nodes}
    outbound: dict[str, list[Edge]] = {node: [] for node in nodes}
    seen: set[tuple[str, str, str, bool | str | None]] = set()
    for edge in definition.edges:
        source = nodes.get(edge.source)
        label = f"'{edge.source}' → '{edge.target}'"
        if source is None or edge.target not in nodes:
            raise Problem(
                "missing_dependency",
                f"Connection {label} references a missing node.",
                nodes=(edge.source, edge.target),
            )
        key = (edge.source, edge.target, edge.port, edge.when)
        if key in seen:
            raise Problem(
                "duplicate_edge",
                f"Connection {label} maps the same port and branch twice.",
                nodes=(edge.source, edge.target),
            )
        seen.add(key)
        if edge.port not in source.kind.output_schema.model_fields:
            raise Problem(
                "invalid_port",
                f"Connection {label} references missing output '{edge.port}'.",
                nodes=(edge.source,),
            )
        if issubclass(source.kind.output_schema, BranchOutput):
            valid_branch = type(edge.when) is bool
        elif issubclass(source.kind.output_schema, SwitchOutput):
            valid_branch = source.kind.branches is not None and edge.when in source.kind.branches(
                source.config
            )
        else:
            valid_branch = edge.when is None
        if not valid_branch:
            raise Problem(
                "invalid_branch",
                f"Connection {label} requires a valid branch for its source.",
                nodes=(edge.source,),
            )
        inbound[edge.target].append(edge)
        outbound[edge.source].append(edge)

    order = topological_order(inbound, outbound)
    for node, compiled in nodes.items():
        if not compiled.kind.input_schema.accepts_connections(len(inbound[node])):
            raise Problem(
                "invalid_connections",
                f"Node '{node}' has an invalid number of incoming connections.",
                nodes=(node,),
            )
    ensure_connected(inbound, outbound, order[0])
    for name, output in definition.output_schema.items():
        source = nodes.get(output.node)
        if source is None or output.port not in source.kind.output_schema.model_fields:
            raise Problem(
                "invalid_output",
                f"Workflow output '{name}' references a missing node or port.",
                nodes=(output.node,),
            )
    return Graph(definition, nodes, inbound, outbound, order)
