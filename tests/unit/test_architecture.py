import ast
from pathlib import Path

import pytest


def dependency_violations(path: Path, source: str) -> list[str]:
    """Static import guard; does not prove runtime authorization or SQL safety."""
    layers = path.parts
    protected = "domain" in layers or "application" in layers
    violations = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            imports = [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            imports = [node.module or ""] + [alias.name for alias in node.names]
        else:
            continue
        for module in imports:
            parts = set(module.split("."))
            forbidden = {
                "infrastructure",
                "interfaces",
                "django",
                "rest_framework",
                "drf_spectacular",
            }
            if "domain" in layers:
                forbidden |= {"application", "adapters"}
            if path.name == "tenant_context.py":
                forbidden |= {"http", "requests", "httpx", "fastapi", "starlette"}
            concrete_repository = {"infrastructure", "repositories"} <= parts
            composition = bool({"infrastructure", "interfaces", "config"}.intersection(layers))
            if (protected and forbidden.intersection(parts)) or (
                concrete_repository and not composition
            ):
                violations.append(module)
    return violations


def test_dependency_direction(source_root):
    for path in source_root.rglob("*.py"):
        assert not dependency_violations(
            path.relative_to(source_root), path.read_text(encoding="utf-8")
        ), path


def test_http_never_uses_operational_authorization(source_root):
    for path in source_root.glob("modules/*/interfaces/**/*.py"):
        source = path.read_text(encoding="utf-8")
        assert "ResolveOperationalContext" not in source, path
        assert "AdministrativeCreditorReader" not in source, path


@pytest.mark.parametrize(
    "path,source",
    [
        ("modules/audit/domain/entities.py", "from django.db import models"),
        ("modules/audit/application/query.py", "from ..infrastructure import service"),
        ("modules/tenancy/domain/entities.py", "from django.db import models"),
        ("modules/tenancy/domain/entities.py", "from ..application import ports"),
        ("modules/tenancy/application/use_cases/list.py", "from django.db import connection"),
        ("modules/tenancy/application/use_cases/list.py", "import rest_framework.request"),
        ("modules/tenancy/application/use_cases/list.py", "from ..infrastructure import models"),
        ("modules/tenancy/application/tenant_context.py", "from http import HTTPStatus"),
        ("modules/tenancy/application/tenant_context.py", "import httpx"),
        (
            "modules/debts/service.py",
            "from modules.tenancy.infrastructure.repositories import DjangoCreditorRepository",
        ),
    ],
)
def test_forbidden_imports_are_detected(path, source):
    assert dependency_violations(Path(path), source)


@pytest.mark.parametrize(
    "path,source",
    [
        ("modules/audit/domain/entities.py", "from dataclasses import dataclass"),
        (
            "modules/audit/application/query.py",
            "from modules.tenancy.application.tenant_context import TenantContext",
        ),
        ("modules/tenancy/domain/entities.py", "from uuid import UUID"),
        (
            "modules/tenancy/application/use_cases/list.py",
            "from modules.tenancy.application.ports.creditor_repository import CreditorRepository",
        ),
        ("modules/tenancy/application/tenant_context.py", "from dataclasses import dataclass"),
        (
            "modules/tenancy/infrastructure/django/management/base.py",
            "from modules.tenancy.infrastructure.repositories import DjangoCreditorRepository",
        ),
        (
            "config/composition.py",
            "from modules.tenancy.infrastructure.repositories import DjangoCreditorRepository",
        ),
    ],
)
def test_allowed_imports_remain_valid(path, source):
    assert not dependency_violations(Path(path), source)
