from __future__ import annotations

import tree_sitter_typescript
from tree_sitter import Language, Node, Parser

from code_intelligence.model import Call, Endpoint, Import, ParsedFile, Symbol
from code_intelligence.parsers.common import count_errors, fingerprint, lines, sql_tables, squash, text, walk

TS = Language(tree_sitter_typescript.language_typescript())
TSX = Language(tree_sitter_typescript.language_tsx())
BRANCHES = {
    "if_statement", "for_statement", "for_in_statement", "while_statement", "do_statement", "switch_case",
    "catch_clause", "ternary_expression",
}
FUNCTIONS = {"arrow_function", "function_expression", "generator_function"}
DECLARATIONS = {"function_declaration", "generator_function_declaration"}
HTTP = {"get", "post", "put", "patch", "delete"}
PRISMA_VERBS = {
    "findMany", "findUnique", "findFirst", "create", "createMany", "update", "updateMany", "upsert", "delete",
    "deleteMany", "count", "aggregate",
}


def parse_typescript(path: str, source: str) -> ParsedFile:
    root = Parser(TSX if path.endswith(".tsx") else TS).parse(source.encode()).root_node
    out = ParsedFile(path=path, language="typescript", syntax_errors=count_errors(root))
    _visit(root, out, None, "")
    for node in walk(root):
        if node.type in {"comment", "import_statement"}:
            start, end = lines(node)
            out.trivial_lines.update(range(start, end + 1))
    return out


def _visit(node: Node, out: ParsedFile, scope: Symbol | None, prefix: str) -> None:
    for child in node.children:
        kind = child.type
        if kind in DECLARATIONS:
            _define(child, child, text(child.child_by_field_name("name")), "function", out, scope, prefix)
        elif kind in {"class_declaration", "abstract_class_declaration"}:
            _define(child, child, text(child.child_by_field_name("name")), "class", out, scope, prefix)
        elif kind == "method_definition":
            _define(child, child, text(child.child_by_field_name("name")), "method", out, scope, prefix)
        elif kind in {"variable_declarator", "public_field_definition"} and _function_value(child) is not None:
            method = scope is not None and scope.kind == "class"
            name = text(child.child_by_field_name("name"))
            _define(_function_value(child), child, name, "method" if method else "function", out, scope, prefix)
        elif kind == "import_statement":
            _import(child, out)
        elif kind == "export_statement" and child.child_by_field_name("source") is not None:
            _reexport(child, out)
        else:
            if kind == "export_statement" and any(c.type == "default" for c in child.children):
                exported = child.child_by_field_name("declaration") or child.child_by_field_name("value")
                named = exported.child_by_field_name("name") if exported is not None else None
                if named is not None or (exported is not None and exported.type == "identifier"):
                    out.default_export = text(named or exported)
            if scope is not None:
                operator = text(child.child_by_field_name("operator")) if kind == "binary_expression" else ""
                if kind in BRANCHES or operator in {"&&", "||", "??"}:
                    scope.complexity += 1
                if kind == "variable_declarator":
                    _variable(child, scope)
            if kind in {"call_expression", "new_expression"}:
                _call(child, out, scope)
            elif kind in {"jsx_opening_element", "jsx_self_closing_element"}:
                name = text(child.child_by_field_name("name"))
                if name[:1].isupper():  # rendering a component depends on it
                    (scope.calls if scope else out.module_calls).append(Call(name, lines(child)[0]))
            _visit(child, out, scope, prefix)


def _function_value(node: Node) -> Node | None:
    value = node.child_by_field_name("value")
    return value if value is not None and value.type in FUNCTIONS else None


def _define(node: Node, outer: Node, name: str, kind: str, out: ParsedFile, scope: Symbol | None, prefix: str):
    start, end = lines(outer)
    symbol = Symbol(
        file=out.path, qualname=prefix + name, kind=kind, start=start, end=end, fingerprint=fingerprint(outer)
    )
    if kind == "class":
        heritage = next((c for c in node.children if c.type == "class_heritage"), None)
        for clause in heritage.children if heritage is not None else []:
            if clause.type == "extends_clause":
                symbol.bases.append(text(clause.child_by_field_name("value")))
    else:
        single = node.child_by_field_name("parameter")
        parameters = node.child_by_field_name("parameters")
        for param in [single] if single is not None else parameters.named_children if parameters else []:
            if param.type == "comment":
                continue
            symbol.params.append(squash(text(param)))
            pattern = param.child_by_field_name("pattern") or param
            for identifier in walk(pattern):
                if identifier.type in {"identifier", "shorthand_property_identifier_pattern"}:
                    symbol.local_names.add(text(identifier))
            annotation = param.child_by_field_name("type")
            if annotation is not None and pattern.type == "identifier":
                symbol.local_types[text(pattern)] = text(annotation).lstrip(": ").strip()
        if scope is not None and scope.kind != "class":
            scope.calls.append(Call(name, start, is_reference=True))
    out.symbols.append(symbol)
    body = node.child_by_field_name("body")
    if body is not None:
        if body.type in {"call_expression", "new_expression"}:  # expression-bodied arrow function
            _call(body, out, symbol)
        _visit(body, out, symbol, prefix + name + ".")


def _variable(node: Node, scope: Symbol) -> None:
    name, value = node.child_by_field_name("name"), node.child_by_field_name("value")
    if name is None:
        return
    for identifier in walk(name):
        if identifier.type in {"identifier", "shorthand_property_identifier_pattern"}:
            scope.local_names.add(text(identifier))
    if name.type == "identifier" and value is not None and value.type == "new_expression":
        scope.local_types[text(name)] = text(value.child_by_field_name("constructor"))


def _call(node: Node, out: ParsedFile, scope: Symbol | None) -> None:
    function = node.child_by_field_name("function") or node.child_by_field_name("constructor")
    if function is None or function.type not in {"identifier", "member_expression"}:
        return
    callee = text(function).replace("?.", ".").replace("!.", ".")
    if any(ch in callee for ch in "()[]{}\n \"'`"):
        attribute = text(function.child_by_field_name("property"))
        callee = f"?.{attribute}" if attribute else ""
    if not callee:
        return
    call = Call(callee, lines(node)[0])
    target = scope.calls if scope else out.module_calls
    arguments = node.child_by_field_name("arguments")
    args = [a for a in arguments.named_children if a.type != "comment"] if arguments is not None else []
    for arg in args:
        if arg.type == "object":
            for pair in arg.named_children:
                if pair.type == "pair":
                    key = text(pair.child_by_field_name("key")).strip("\"'")
                    call.kwargs[key] = squash(text(pair.child_by_field_name("value")))
                elif pair.type == "shorthand_property_identifier":
                    call.kwargs[text(pair)] = text(pair)
        else:
            call.args.append(squash(text(arg)))
        if arg.type == "identifier":
            target.append(Call(text(arg), lines(arg)[0], is_reference=True))
        if scope and arg.type in {"string", "template_string"}:
            scope.tables |= sql_tables(text(arg))
    parts = callee.split(".")
    if scope and len(parts) >= 3 and parts[-1] in PRISMA_VERBS and "prisma" in parts[-3].lower():
        scope.tables.add(parts[-2].lower())
    target.append(call)

    # Express-style routes: router.get("/orders/:id", middleware, handler)
    if len(parts) == 2 and parts[1] in HTTP and len(args) >= 2 and args[0].type == "string":
        route = text(args[0]).strip("\"'")
        if route.startswith("/") and scope is None:
            handler = args[-1]
            name = text(handler) if handler.type in {"identifier", "member_expression"} else ""
            if handler.type in FUNCTIONS:
                name = f"<{parts[1].upper()} {route}>"
                _define(handler, handler, name, "function", out, None, "")
            if name:
                out.endpoints.append(Endpoint(parts[1].upper(), route, name, lines(node)[0]))


def _import(node: Node, out: ParsedFile) -> None:
    module = text(node.child_by_field_name("source")).strip("\"'")
    line = lines(node)[0]
    clause = next((c for c in node.children if c.type == "import_clause"), None)
    if clause is None:
        out.imports.append(Import("", module, None, line))
        return
    for part in clause.named_children:
        if part.type == "identifier":
            out.imports.append(Import(text(part), module, "default", line))
        elif part.type == "namespace_import":
            out.imports.append(Import(text(part.named_children[0]), module, None, line))
        elif part.type == "named_imports":
            for spec in part.named_children:
                name = text(spec.child_by_field_name("name"))
                out.imports.append(Import(text(spec.child_by_field_name("alias")) or name, module, name, line))


def _reexport(node: Node, out: ParsedFile) -> None:
    module = text(node.child_by_field_name("source")).strip("\"'")
    line = lines(node)[0]
    clause = next((c for c in node.children if c.type == "export_clause"), None)
    if clause is None:
        out.imports.append(Import("*", module, "*", line))
        return
    for spec in clause.named_children:
        name = text(spec.child_by_field_name("name"))
        out.imports.append(Import(text(spec.child_by_field_name("alias")) or name, module, name, line))
