import ast
from pathlib import Path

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


def test_the_commands_and_rules_do_not_import_the_api_or_the_database():
    files = [ROOT / "ctenex/domain/commands.py", ROOT / "ctenex/domain/rules.py"]

    assert _violations(files, (*ENGINE_FORBIDDEN, "fastapi")) == []


def test_only_persistence_the_migration_service_and_alembic_import_the_table_classes():
    allowed = tuple(str(ROOT / p) for p in TABLE_IMPORTERS)
    files = [
        f
        for folder in ("ctenex", "alembic")
        for f in (ROOT / folder).rglob("*.py")
        if not str(f).startswith(allowed)
    ]

    assert _violations(files, ("ctenex.domain.persistence.tables",)) == []
