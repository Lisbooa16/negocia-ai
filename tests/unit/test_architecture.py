import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def test_dependency_direction(source_root):
    for path in (source_root / "modules").rglob("*.py"):
        layers = path.relative_to(ROOT / "src/modules").parts
        if "domain" not in layers and "application" not in layers:
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imports = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom):
                imports = [node.module or ""] + [alias.name for alias in node.names]
            else:
                continue
            for module in imports:
                parts = module.split(".")
                assert "infrastructure" not in parts, (path, module)
                assert "interfaces" not in parts, (path, module)
                if "domain" in layers:
                    assert not {
                        "django",
                        "rest_framework",
                        "drf_spectacular",
                        "application",
                        "adapters",
                    }.intersection(parts), (path, module)
