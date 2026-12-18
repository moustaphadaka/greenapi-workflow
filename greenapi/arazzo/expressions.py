"""Arazzo runtime expressions and simple criteria (P05-T01).

Supported expressions: ``$url``, ``$method``, ``$statusCode``,
``$request.{header,query,path}.<name>``, ``$request.body[#/ptr]``,
``$response.header.<name>``, ``$response.body[#/ptr]``, ``$inputs.<name>``,
``$outputs.<name>``, ``$steps.<id>.outputs.<name>``,
``$workflows.<id>.{inputs,outputs}.<name>`` and ``$components.parameters.<name>``,
each optionally followed by a JSON pointer (``#/a/0/b``). Expressions can be
embedded in strings as ``{$inputs.id}``. Simple conditions support literals,
``== != < <= > >=``, ``&& || !``, parentheses, ``[index]`` and ``.property``.
Anything else fails with exit 5 and names the construct.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Mapping

from greenapi.errors import InputError

_EMBEDDED = re.compile(r"\{(\$[^{}]+)\}")
_STEP_ID = r"[A-Za-z0-9_\-]+"


class ExpressionError(InputError):
    """A runtime expression without a value at this point of the workflow."""


class UnsupportedConstruct(ExpressionError):
    """A construct outside the supported subset (exit 5, names the construct)."""


_MISSING = object()


@dataclass
class RequestData:
    url: str = ""
    method: str = ""
    headers: Mapping[str, str] = field(default_factory=dict)
    query: Mapping[str, str] = field(default_factory=dict)
    path: Mapping[str, str] = field(default_factory=dict)
    body: Any = None


@dataclass
class ResponseData:
    status: int = 0
    headers: Mapping[str, str] = field(default_factory=dict)
    body: Any = None


@dataclass
class EvalContext:
    inputs: Mapping[str, Any] = field(default_factory=dict)
    steps: Mapping[str, Mapping[str, Any]] = field(default_factory=dict)
    workflows: Mapping[str, Mapping[str, Any]] = field(default_factory=dict)
    outputs: Mapping[str, Any] = field(default_factory=dict)
    components: Mapping[str, Any] = field(default_factory=dict)
    request: RequestData | None = None
    response: ResponseData | None = None


def is_expression(value: Any) -> bool:
    return isinstance(value, str) and value.startswith("$")


def json_pointer(document: Any, pointer: str, *, expression: str) -> Any:
    if pointer in ("", "/"):
        return document
    if not pointer.startswith("/"):
        raise UnsupportedConstruct(f"Invalid JSON pointer {pointer!r} in {expression!r}")
    node = document
    for raw in pointer[1:].split("/"):
        token = raw.replace("~1", "/").replace("~0", "~")
        if isinstance(node, Mapping) and token in node:
            node = node[token]
        elif isinstance(node, list) and token.isdigit() and int(token) < len(node):
            node = node[int(token)]
        else:
            return _MISSING
    return node


def _header(headers: Mapping[str, str], name: str) -> Any:
    wanted = name.lower()
    for key, value in headers.items():
        if key.lower() == wanted:
            return value
    return _MISSING


def _named(mapping: Mapping[str, Any], name: str) -> Any:
    if name in mapping:
        return mapping[name]
    node: Any = mapping
    for part in name.split("."):
        if isinstance(node, Mapping) and part in node:
            node = node[part]
        else:
            return _MISSING
    return node


def resolve(expression: str, context: EvalContext) -> Any:
    """Value of one runtime expression; raises when it cannot be resolved."""

    value = _resolve(expression.strip(), context)
    if value is _MISSING:
        raise ExpressionError(f"Runtime expression {expression!r} has no value at this point of the workflow.")
    return value


def try_resolve(expression: str, context: EvalContext) -> tuple[bool, Any]:
    value = _resolve(expression.strip(), context)
    return (value is not _MISSING), (None if value is _MISSING else value)


def _resolve(expression: str, context: EvalContext) -> Any:
    base, _, pointer = expression.partition("#")
    pointer = pointer if "#" in expression else None
    value = _resolve_base(base, expression, context)
    if pointer is not None and value is not _MISSING:
        value = json_pointer(value, pointer, expression=expression)
    return value


def _resolve_base(base: str, expression: str, context: EvalContext) -> Any:
    request, response = context.request, context.response
    if base == "$url":
        return request.url if request else _MISSING
    if base == "$method":
        return request.method if request else _MISSING
    if base == "$statusCode":
        return response.status if response else _MISSING
    if base.startswith("$request."):
        if request is None:
            return _MISSING
        rest = base[len("$request."):]
        if rest == "body":
            return request.body
        source, _, name = rest.partition(".")
        if source == "header":
            return _header(request.headers, name)
        if source == "query":
            return request.query.get(name, _MISSING)
        if source == "path":
            return request.path.get(name, _MISSING)
        raise UnsupportedConstruct(f"Unsupported request source in {expression!r}")
    if base.startswith("$response."):
        if response is None:
            return _MISSING
        rest = base[len("$response."):]
        if rest == "body":
            return response.body
        source, _, name = rest.partition(".")
        if source == "header":
            return _header(response.headers, name)
        raise UnsupportedConstruct(f"Unsupported response source in {expression!r} (only header and body exist)")
    if base.startswith("$inputs."):
        return _named(context.inputs, base[len("$inputs."):])
    if base.startswith("$outputs."):
        return _named(context.outputs, base[len("$outputs."):])
    match = re.fullmatch(rf"\$steps\.({_STEP_ID})\.outputs\.(.+)", base)
    if match:
        step = context.steps.get(match.group(1))
        if step is None:
            return _MISSING
        return _named(step.get("outputs") or {}, match.group(2))
    match = re.fullmatch(rf"\$workflows\.({_STEP_ID})\.(inputs|outputs)\.(.+)", base)
    if match:
        workflow = context.workflows.get(match.group(1))
        if workflow is None:
            return _MISSING
        return _named(workflow.get(match.group(2)) or {}, match.group(3))
    match = re.fullmatch(r"\$components\.parameters\.(.+)", base)
    if match:
        parameter = (context.components.get("parameters") or {}).get(match.group(1))
        return parameter if parameter is not None else _MISSING
    construct = base.split(".", 2)[0] + ("." + base.split(".")[1] if base.count(".") >= 1 else "")
    raise UnsupportedConstruct(f"Unsupported runtime expression construct {construct!r} in {expression!r}")


def interpolate(value: Any, context: EvalContext) -> Any:
    """Evaluate a full expression, embedded ``{$...}`` parts, or nested structures."""

    if isinstance(value, str):
        if value.startswith("$") and not _EMBEDDED.search(value):
            return resolve(value, context)
        if _EMBEDDED.search(value):
            return _EMBEDDED.sub(lambda m: _text(resolve(m.group(1), context)), value)
        return value
    if isinstance(value, Mapping):
        return {key: interpolate(child, context) for key, child in value.items()}
    if isinstance(value, list):
        return [interpolate(child, context) for child in value]
    return value


def _text(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if value is None:
        return ""
    return str(value)


# -- simple conditions ---------------------------------------------------
_TOKEN = re.compile(
    r"""\s*(?:
        (?P<op>==|!=|<=|>=|&&|\|\||<|>|!|\(|\))
      | (?P<string>'(?:[^'\\]|\\.)*')
      | (?P<number>-?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?)
      | (?P<word>true|false|null)
      | (?P<expr>\$[^\s()=!<>&|]+)
    )""",
    re.VERBOSE,
)


def _tokenise(condition: str) -> list[tuple[str, str]]:
    tokens, position = [], 0
    text = condition.strip()
    while position < len(text):
        match = _TOKEN.match(text, position)
        if not match or match.end() == position:
            raise UnsupportedConstruct(f"Unsupported construct in condition {condition!r} near {text[position:position + 20]!r}")
        kind = match.lastgroup
        tokens.append((kind, match.group(kind)))
        position = match.end()
        while position < len(text) and text[position].isspace():
            position += 1
    return tokens


def _navigate(value: Any, suffix: str, condition: str) -> Any:
    for part in re.findall(r"\[(\d+)\]|\.([A-Za-z0-9_\-]+)", suffix):
        index, name = part
        if index:
            value = value[int(index)] if isinstance(value, list) and int(index) < len(value) else _MISSING
        elif name == "length" and isinstance(value, (list, str, Mapping)):
            value = len(value)
        else:
            value = value.get(name, _MISSING) if isinstance(value, Mapping) else _MISSING
        if value is _MISSING:
            return _MISSING
    return value


def _comparable(left: Any, right: Any) -> tuple[Any, Any]:
    def number(value: Any) -> Any:
        if isinstance(value, bool) or value is None:
            return value
        if isinstance(value, (int, float)):
            return value
        if isinstance(value, str):
            try:
                return float(value) if "." in value or "e" in value.lower() else int(value)
            except ValueError:
                return value
        return value

    if isinstance(left, (int, float)) and not isinstance(left, bool) or isinstance(right, (int, float)) and not isinstance(right, bool):
        return number(left), number(right)
    return left, right


class _Parser:
    def __init__(self, condition: str, context: EvalContext) -> None:
        self.condition = condition
        self.tokens = _tokenise(condition)
        self.index = 0
        self.context = context

    def peek(self) -> tuple[str, str] | None:
        return self.tokens[self.index] if self.index < len(self.tokens) else None

    def take(self) -> tuple[str, str]:
        token = self.peek()
        if token is None:
            raise UnsupportedConstruct(f"Incomplete condition {self.condition!r}")
        self.index += 1
        return token

    def parse(self) -> bool:
        value = self.or_expr()
        if self.peek() is not None:
            raise UnsupportedConstruct(f"Unsupported construct in condition {self.condition!r} near {self.peek()[1]!r}")
        return bool(value) if value is not _MISSING else False

    def or_expr(self) -> Any:
        value = self.and_expr()
        while self.peek() == ("op", "||"):
            self.take()
            right = self.and_expr()
            value = _truthy(value) or _truthy(right)
        return value

    def and_expr(self) -> Any:
        value = self.not_expr()
        while self.peek() == ("op", "&&"):
            self.take()
            right = self.not_expr()
            value = _truthy(value) and _truthy(right)
        return value

    def not_expr(self) -> Any:
        if self.peek() == ("op", "!"):
            self.take()
            return not _truthy(self.not_expr())
        return self.comparison()

    def comparison(self) -> Any:
        left = self.primary()
        token = self.peek()
        if token and token[0] == "op" and token[1] in ("==", "!=", "<", "<=", ">", ">="):
            operator = self.take()[1]
            right = self.primary()
            if left is _MISSING or right is _MISSING:
                return operator == "!=" and not (left is _MISSING and right is _MISSING)
            a, b = _comparable(left, right)
            try:
                return {
                    "==": lambda: a == b, "!=": lambda: a != b, "<": lambda: a < b,
                    "<=": lambda: a <= b, ">": lambda: a > b, ">=": lambda: a >= b,
                }[operator]()
            except TypeError:
                return False
        return left

    def primary(self) -> Any:
        kind, text = self.take()
        if kind == "op" and text == "(":
            value = self.or_expr()
            if self.take() != ("op", ")"):
                raise UnsupportedConstruct(f"Missing ')' in condition {self.condition!r}")
            return value
        if kind == "string":
            return re.sub(r"\\(.)", r"\1", text[1:-1])
        if kind == "number":
            return float(text) if any(c in text for c in ".eE") else int(text)
        if kind == "word":
            return {"true": True, "false": False, "null": None}[text]
        if kind == "expr":
            match = re.match(r"^(\$[^\[]*?)((?:\[\d+\]|\.length)*)$", text)
            base, suffix = (match.group(1), match.group(2)) if match else (text, "")
            found, value = try_resolve(base, self.context)
            if not found:
                return _MISSING
            return _navigate(value, suffix, self.condition) if suffix else value
        raise UnsupportedConstruct(f"Unsupported construct {text!r} in condition {self.condition!r}")


def _truthy(value: Any) -> bool:
    return False if value is _MISSING else bool(value)


def evaluate_condition(condition: str, context: EvalContext) -> bool:
    return _Parser(str(condition), context).parse()


def evaluate_criterion(criterion: Mapping[str, Any], context: EvalContext) -> bool:
    """One Criterion Object: ``simple`` (default) or ``regex``."""

    kind = criterion.get("type", "simple")
    if isinstance(kind, Mapping):
        kind = kind.get("type")
    condition = str(criterion.get("condition", ""))
    if kind in (None, "simple"):
        if criterion.get("context"):
            raise UnsupportedConstruct("A simple criterion with a 'context' is not supported; put the expression in the condition.")
        return evaluate_condition(condition, context)
    if kind == "regex":
        target = criterion.get("context")
        if not target:
            raise UnsupportedConstruct("A regex criterion needs a 'context' expression.")
        found, value = try_resolve(str(target), context)
        return found and value is not None and re.search(condition, _text(value)) is not None
    raise UnsupportedConstruct(
        f"Criterion type {kind!r} is not supported (supported: simple, regex); "
        "use a simple condition with $response.body#/pointer."
    )
