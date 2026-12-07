import ast
import importlib
from pathlib import Path

from ctenex.domain.outcomes import Outcome, Rejection

ROOT = Path(__file__).parents[2]

# The engine decides; it never talks to Postgres, SQLAlchemy or the API
ENGINE_FORBIDDEN = (
    "sqlalchemy",
    "ctenex.api",
    "ctenex.core.db",
    "ctenex.domain.persistence",
)
# Where the table classes may be imported
TABLE_IMPORTERS = (
    "ctenex/domain/persistence/",
    "ctenex/init_db.py",
    "ctenex/seed.py",
    "alembic/",
)


def _imports(path: Path) -> set[str]:
    modules: set[str] = set()
    for node in ast.walk(ast.parse(path.read_text())):
        if isinstance(node, ast.ImportFrom) and node.module:
            modules.add(node.module)
            modules.update(f"{node.module}.{alias.name}" for alias in node.names)
        elif isinstance(node, ast.Import):
            modules.update(alias.name for alias in node.names)
    return modules


def _violations(files: list[Path], forbidden: tuple[str, ...]) -> list[str]:
    return [
        f"{file.relative_to(ROOT)} imports {module}"
        for file in files
        for module in sorted(_imports(file))
        if module.startswith(forbidden)
    ]


def test_the_engine_does_not_import_persistence_sqlalchemy_or_the_api():
    files = [*(ROOT / "ctenex/domain/engine").rglob("*.py")]
    files += [ROOT / "ctenex/domain/enums.py"]

    assert _violations(files, ENGINE_FORBIDDEN) == []


def test_the_commands_rules_and_outcomes_do_not_import_the_api_or_the_database():
    files = [
        ROOT / "ctenex/domain/commands.py",
        *(ROOT / "ctenex/domain/rules").rglob("*.py"),
        ROOT / "ctenex/domain/outcomes.py",
    ]

    assert _violations(files, (*ENGINE_FORBIDDEN, "fastapi")) == []


# The engine's core: given the same book and the same inputs, it gives the same
# result, so it reads no clock and draws no id. The dispatcher and the rebuild are
# its shell, and supply both.
ENGINE_CORE = (
    "ctenex/domain/engine/matching_engine",
    "ctenex/domain/engine/order_book",
    "ctenex/domain/engine/models.py",
    "ctenex/domain/engine/replay.py",
    "ctenex/domain/engine/transitions.py",
)
EFFECTS = {"uuid1", "uuid4", "now", "utcnow", "today", "time", "perf_counter"}


def _effects(path: Path) -> list[str]:
    tree = ast.parse(path.read_text())
    calls = (n.func for n in ast.walk(tree) if isinstance(n, ast.Call))
    names = (
        f.attr if isinstance(f, ast.Attribute) else f.id
        for f in calls
        if isinstance(f, ast.Attribute | ast.Name)
    )
    imported = (
        alias.name
        for n in ast.walk(tree)
        if isinstance(n, ast.ImportFrom)
        for alias in n.names
    )
    return sorted(set(names) & EFFECTS | set(imported) & EFFECTS)


def test_the_engine_core_reads_no_clock_and_draws_no_id():
    files = [
        f
        for p in ENGINE_CORE
        for f in ((ROOT / p).rglob("*.py") if (ROOT / p).is_dir() else [ROOT / p])
    ]

    assert {
        str(f.relative_to(ROOT)): effects for f in files if (effects := _effects(f))
    } == {}


def test_only_persistence_the_migration_service_and_alembic_import_the_table_classes():
    allowed = tuple(str(ROOT / p) for p in TABLE_IMPORTERS)
    files = [
        f
        for folder in ("ctenex", "alembic")
        for f in (ROOT / folder).rglob("*.py")
        if not str(f).startswith(allowed)
    ]

    assert _violations(files, ("ctenex.domain.persistence.tables",)) == []


def test_no_class_is_both_an_outcome_and_a_rejection():
    # A command's result is told apart by its class, which needs the two disjoint
    for path in (ROOT / "ctenex").rglob("*.py"):
        importlib.import_module(".".join(path.relative_to(ROOT).with_suffix("").parts))

    assert set(_subclasses(Outcome)) & set(_subclasses(Rejection)) == set()


def _subclasses(cls: type) -> list[type]:
    return [
        sub for child in cls.__subclasses__() for sub in (child, *_subclasses(child))
    ]
