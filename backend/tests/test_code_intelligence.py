import pytest

from code_intelligence.changes import ChangedFile, analyze_changes
from code_intelligence.dependency_graph import build_graph
from code_intelligence.impact_analysis import analyze_impact
from code_intelligence.parsers import is_supported, parse
from demo.pull_requests import PULL_REQUESTS, base_tree


def run(base: dict, changes: dict):
    files = [
        ChangedFile(
            path=p, status="added" if p not in base else "removed" if new is None else "modified",
            base_source=base.get(p), head_source=new,
        )
        for p, new in changes.items()
    ]
    head = {p: s for p, s in {**base, **changes}.items() if s is not None}
    change_set = analyze_changes(files)
    snapshot = {p: parse(p, s) for p, s in head.items() if is_supported(p)}
    return change_set, analyze_impact(snapshot, change_set)


def demo(number):
    pr = next(p for p in PULL_REQUESTS if p["number"] == number)
    return run(base_tree(), pr["changes"])


def graph_of(files):
    return build_graph([parse(p, s) for p, s in files.items()])


def edge(graph, source, target, kind="calls"):
    found = graph.edges.get((source, target, kind))
    return found.provenance if found else None


def test_prd_payment_example():
    changes, impact = demo(284)
    [symbol] = changes.symbols
    assert (symbol.name, symbol.file, symbol.change) == ("process_payment", "services/payment_service.py", "modified")
    assert symbol.changed_lines == [[5, 9]]
    assert "payment_gateway.charge(): argument retry=True added" in symbol.call_changes
    assert "payment_gateway.charge(): argument timeout=30 added" in symbol.call_changes

    assert {c["name"] for c in impact.components} == {"services/order_service", "services/billing_service", "api/orders"}
    endpoint = next(i for i in impact.impacted if i["name"] == "POST /orders/{order_id}/complete")
    assert [step["id"] for step in endpoint["path"]] == [
        "services/payment_service.py::process_payment",
        "services/order_service.py::complete_order",
        "api/orders.py::complete",
        "endpoint:POST /orders/{order_id}/complete (api/orders.py)",
    ]
    assert all(i["provenance"] == "observed" for i in impact.impacted)
    assert [t["name"] for t in impact.tests] == ["test_complete_order_charges_customer"]
    assert impact.untested == []


def test_removed_function_reports_callers_left_behind():
    _, impact = demo(288)
    assert [(b["removed"], b["caller"]) for b in impact.broken_callers] == [
        ("services/payment_gateway.py::refund", "services/payment_service.py::refund_payment")
    ]


def test_module_level_change_reaches_importers():
    changes, impact = demo(285)
    assert changes.module_changes == [{"file": "db/connection.py", "lines": [[3, 3]]}]
    assert "services/order_service" in {c["name"] for c in impact.components}


def test_typescript_jsx_caller_and_unsupported_language():
    changes, impact = demo(287)
    assert [s.name for s in changes.symbols] == ["formatMoney"]
    assert [i["id"] for i in impact.impacted] == ["web/src/Receipt.tsx::Receipt"]
    assert any("exporter/main.go: unsupported" in item for item in changes.limitations)


def test_documentation_change_has_no_symbols_or_limitations():
    changes, impact = demo(286)
    assert not changes.symbols and not changes.limitations and not impact.impacted


def test_comment_docstring_and_formatting_edits_are_not_changes():
    before = 'def f(a, b):\n    return g(a, b)\n'
    after = 'def f(a,  b):\n    """Doc."""\n    # note\n    return g(a,\n        b)\n'
    changes, _ = run({"m.py": before}, {"m.py": after})
    assert changes.symbols == []


def test_syntax_error_is_reported_not_hidden():
    changes, _ = run({"m.py": "def f():\n    pass\n"}, {"m.py": "def f(:\n    pas s\n"})
    assert any("syntax error" in item for item in changes.limitations)


def test_property_setter_is_compared_separately_from_getter():
    src = "class A:\n    @property\n    def x(self):\n        return 1\n    @x.setter\n    def x(self, v):\n        pass\n"
    changes, _ = run({"m.py": src}, {"m.py": src.replace("return 1", "return 2")})
    assert [s.name for s in changes.symbols] == ["A.x"]


def test_python_resolution_strategies():
    graph = graph_of({
        "src/pkg/__init__.py": "from .core import Client as Client, helper\n",
        "src/pkg/core.py": (
            "class Base:\n    def ping(self): pass\n"
            "class Client(Base):\n    def __init__(self): pass\n    def fetch_all(self):\n        self.ping()\n"
            "def helper(): pass\n"
        ),
        "app.py": (
            "import pkg\nfrom pkg import helper\n"
            "def a():\n    c = pkg.Client()\n    c.fetch_all()\n"
            "def b(helper):\n    helper()\n"
            "def d(x):\n    x.fetch_all()\n"
            "def e():\n    helper()\n"
        ),
    })
    core = "src/pkg/core.py::"
    assert edge(graph, "app.py::a", core + "Client") == "observed"  # through the __init__ re-export
    assert edge(graph, "app.py::a", core + "Client.fetch_all") == "observed"  # constructed local type
    assert edge(graph, core + "Client.fetch_all", core + "Base.ping") == "observed"  # inherited
    assert edge(graph, "app.py::e", core + "helper") == "observed"
    assert edge(graph, "app.py::b", core + "helper") is None  # shadowed by a parameter
    assert edge(graph, "app.py::d", core + "Client.fetch_all") == "inferred"  # name match only


def test_typescript_barrels_defaults_routes_and_tables():
    graph = graph_of({
        "src/db.ts": "export default function save(x: number) { return prisma.order.create({ data: x }); }\n",
        "src/index.ts": 'export { default as save } from "./db";\nexport * from "./util";\n',
        "src/util.ts": "export const twice = (n: number) => n * 2;\n",
        "src/routes.ts": (
            'import { save, twice } from "@/index";\n'
            'function handler(req, res) { save(twice(1)); }\n'
            'router.post("/orders", handler);\n'
        ),
    })
    assert edge(graph, "src/routes.ts::handler", "src/db.ts::save") == "observed"
    assert edge(graph, "src/routes.ts::handler", "src/util.ts::twice") == "observed"
    assert edge(graph, "src/db.ts::save", "table:order", "queries") == "observed"
    assert edge(graph, "endpoint:POST /orders (src/routes.ts)", "src/routes.ts::handler", "handles") == "observed"


@pytest.mark.parametrize("name", ["a.py", "a.ts", "a.tsx"])
def test_empty_and_garbage_input_do_not_crash(name):
    for source in ("", "\x00\x01{{{((", "é" * 50):
        parse(name, source)


def test_untested_methods_are_reported_once_per_class_unless_a_test_builds_it():
    new = "class D:\n    def __init__(self): pass\n    def run_it(self): pass\n"
    _, impact = run({}, {"d.py": new})
    assert impact.untested == ["d.py::D"]
    _, impact = run({}, {"d.py": new, "test_d.py": "from d import D\ndef test_d():\n    D()\n"})
    assert impact.untested == []
