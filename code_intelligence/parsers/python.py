from __future__ import annotations

import tree_sitter_python
from tree_sitter import Language, Node, Parser

from code_intelligence.model import Call, Endpoint, Import, ParsedFile, Symbol
from code_intelligence.parsers.common import count_errors, fingerprint, lines, sql_tables, squash, text, walk

LANGUAGE = Language(tree_sitter_python.language())
BRANCHES = {
    "if_statement", "elif_clause", "for_statement", "while_statement", "except_clause", "case_clause",
    "conditional_expression", "boolean_operator", "if_clause", "for_in_clause",
}
HTTP = {"get", "post", "put", "patch", "delete", "route", "websocket"}


def parse_python(path: str, source: str) -> ParsedFile:
    root = Parser(LANGUAGE).parse(source.encode()).root_node
    out = ParsedFile(path=path, language="python", syntax_errors=count_errors(root))
    _visit(root, out, scope=None, prefix="")
    for node in walk(root):
        if node.type in {"comment", "import_statement", "import_from_statement"}:
            start, end = lines(node)
            out.trivial_lines.update(range(start, end + 1))
    return out


def _visit(node: Node, out: ParsedFile, scope: Symbol | None, prefix: str) -> None:
    for child in node.children:
        kind = child.type
        if kind == "decorated_definition":
            definition = child.child_by_field_name("definition")
            symbol = _define(definition, out, scope, prefix, outer=child)
            for decorator in (c for c in child.children if c.type == "decorator"):
                _decorator(decorator, symbol, out)
        elif kind in {"function_definition", "class_definition"}:
            _define(child, out, scope, prefix, outer=child)
        elif kind == "import_statement":
            for item in child.children_by_field_name("name"):
                if item.type == "aliased_import":
                    module = text(item.child_by_field_name("name"))
                    out.imports.append(Import(text(item.child_by_field_name("alias")), module, None, lines(child)[0]))
                else:
                    out.imports.append(Import(text(item), text(item), None, lines(child)[0]))
        elif kind == "import_from_statement":
            _import_from(child, out)
        else:
            if scope is not None:
                if kind in BRANCHES:
                    scope.complexity += 1
                if kind == "assignment":
                    _assignment(child, scope)
                if kind in {"for_statement", "for_in_clause"}:
                    _bind(child.child_by_field_name("left"), scope)
            if kind == "call":
                _call(child, out, scope)
            _visit(child, out, scope, prefix)


def _define(node: Node, out: ParsedFile, scope: Symbol | None, prefix: str, outer: Node) -> Symbol:
    name = text(node.child_by_field_name("name"))
    is_class = node.type == "class_definition"
    in_class = scope is not None and scope.kind == "class"
    start, end = lines(outer)
    body = node.child_by_field_name("body")
    symbol = Symbol(
        file=out.path,
        qualname=prefix + name,
        kind="class" if is_class else "method" if in_class else "function",
        start=start,
        end=end,
        fingerprint=fingerprint(outer, skip=_docstring(body)),
    )
    if is_class:
        supers = node.child_by_field_name("superclasses")
        if supers is not None:
            symbol.bases = [text(c) for c in supers.children if c.type in {"identifier", "attribute"}]
    else:
        _parameters(node.child_by_field_name("parameters"), symbol, out)
        if scope is not None and scope.kind != "class":
            scope.calls.append(Call(name, start, is_reference=True))  # a closure is part of its parent
            scope.local_names.discard(name)
    out.symbols.append(symbol)
    if body is not None:
        _visit(body, out, symbol, prefix + name + ".")
    return symbol


def _docstring(body: Node | None) -> set[int]:
    if body is None or not body.named_children:
        return set()
    first = body.named_children[0]
    if first.type == "expression_statement" and first.named_children and first.named_children[0].type == "string":
        return {first.id}
    return set()


def _parameters(node: Node | None, symbol: Symbol, out: ParsedFile) -> None:
    for param in node.named_children if node is not None else []:
        if param.type == "comment":
            continue
        symbol.params.append(squash(text(param)))
        name = param.child_by_field_name("name") or next(
            (c for c in walk(param) if c.type == "identifier"), None
        )
        if name is None:
            continue
        symbol.local_names.add(text(name))
        annotation = param.child_by_field_name("type")
        if annotation is not None:
            symbol.local_types[text(name)] = text(annotation).split("|")[0].strip().strip("\"'")
        value = param.child_by_field_name("value")
        if value is not None and value.type == "call":  # e.g. db=Depends(get_db)
            _call(value, out, symbol)


def _bind(target: Node | None, scope: Symbol) -> None:
    if target is None:
        return
    if target.type == "identifier":
        scope.local_names.add(text(target))
    elif target.type in {"pattern_list", "tuple_pattern", "list_pattern"}:
        for child in target.named_children:
            _bind(child, scope)


def _assignment(node: Node, scope: Symbol) -> None:
    left, right = node.child_by_field_name("left"), node.child_by_field_name("right")
    _bind(left, scope)
    if left is not None and left.type == "identifier" and right is not None and right.type == "call":
        function = text(right.child_by_field_name("function"))
        if function.rsplit(".", 1)[-1][:1].isupper():  # constructor by PEP 8 convention
            scope.local_types[text(left)] = function


def _call(node: Node, out: ParsedFile, scope: Symbol | None) -> None:
    function = node.child_by_field_name("function")
    if function is None or function.type not in {"identifier", "attribute"}:
        return
    callee = text(function)
    if any(ch in callee for ch in "()[]{}\n \"'"):  # chained expression: keep only the final attribute
        attribute = text(function.child_by_field_name("attribute"))
        callee = f"?.{attribute}" if attribute else ""
    if not callee:
        return
    call = Call(callee, lines(node)[0])
    target = scope.calls if scope else out.module_calls
    arguments = node.child_by_field_name("arguments")
    last = callee.rsplit(".", 1)[-1]
    for arg in arguments.named_children if arguments is not None else []:
        if arg.type == "keyword_argument":
            value = arg.child_by_field_name("value")
            call.kwargs[text(arg.child_by_field_name("name"))] = squash(text(value))
            arg = value
        elif arg.type != "comment":
            call.args.append(squash(text(arg)))
        if arg is not None and arg.type == "identifier":
            target.append(Call(text(arg), lines(arg)[0], is_reference=True))
        if scope and arg is not None and arg.type in {"string", "concatenated_string"}:
            scope.tables |= sql_tables(text(arg))
        if scope and last in {"text"} and arg is not None:
            scope.tables |= sql_tables(text(arg))
    if scope and last in {"query", "select"} and call.args and call.args[0][:1].isupper():
        scope.tables.add(call.args[0].split(".")[0].lower())
    if scope and ".objects." in callee:
        scope.tables.add(callee.split(".objects.")[0].rsplit(".", 1)[-1].lower())
    target.append(call)


def _import_from(node: Node, out: ParsedFile) -> None:
    module = text(node.child_by_field_name("module_name"))
    line = lines(node)[0]
    for item in node.children_by_field_name("name"):
        if item.type == "aliased_import":
            name = text(item.child_by_field_name("name"))
            out.imports.append(Import(text(item.child_by_field_name("alias")), module, name, line))
        else:
            out.imports.append(Import(text(item), module, text(item), line))
    if any(c.type == "wildcard_import" for c in node.children):
        out.imports.append(Import("*", module, "*", line))


def _decorator(node: Node, symbol: Symbol, out: ParsedFile) -> None:
    call = next((c for c in node.children if c.type == "call"), None)
    if call is None:
        name = next((c for c in node.children if c.type in {"identifier", "attribute"}), None)
        if name is not None:
            symbol.calls.append(Call(text(name), lines(node)[0], is_reference=True))
        return
    _call(call, out, symbol)
    function, arguments = call.child_by_field_name("function"), call.child_by_field_name("arguments")
    verb = text(function).rsplit(".", 1)[-1]
    if function is None or function.type != "attribute" or verb not in HTTP or arguments is None:
        return
    first = arguments.named_children[0] if arguments.named_children else None
    if first is None or first.type != "string":
        return
    methods = [verb.upper()]
    if verb == "route":
        listed = next(
            (a for a in arguments.named_children if text(a.child_by_field_name("name")) == "methods"), None
        )
        methods = [text(s).strip("\"'").upper() for s in walk(listed) if s.type == "string"] if listed else ["GET"]
    for method in methods:
        out.endpoints.append(Endpoint(method, text(first).strip("\"'"), symbol.qualname, lines(node)[0]))
