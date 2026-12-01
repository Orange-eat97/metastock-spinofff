"""Production services may communicate by contracts, never Python imports."""

import ast
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
PACKAGES = {
    ROOT / "services" / "market-data" / "src": "market_data",
    ROOT / "services" / "signal" / "src": "signal_service",
    ROOT / "services" / "backtest" / "src": "backtest",
    ROOT / "services" / "evaluation" / "src": "evaluation",
    ROOT / "coordinator" / "src": "coordinator",
}


def test_no_service_imports_another_services_code():
    violations = []
    all_packages = set(PACKAGES.values())
    for source_root, own_package in PACKAGES.items():
        forbidden = all_packages - {own_package}
        for path in source_root.rglob("*.py"):
            tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
            for node in ast.walk(tree):
                names = []
                if isinstance(node, ast.Import):
                    names = [alias.name for alias in node.names]
                elif isinstance(node, ast.ImportFrom) and node.module:
                    names = [node.module]
                for name in names:
                    if name.split(".", 1)[0] in forbidden:
                        violations.append(
                            f"{path.relative_to(ROOT)}:{node.lineno} imports {name}"
                        )
    assert not violations, "\n".join(violations)
