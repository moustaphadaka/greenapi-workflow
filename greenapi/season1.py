"""Locate and load the season-1 analyzer files.

The endpoints stage and the ADR checker reuse the season-1 analyzer
unchanged (decision D2).  Its scripts resolve paths relative to their own
repository root, so they are used from one of two complete layouts:

* the clone this package lives in (``scripts/``, ``dashboard/`` and the root
  configuration files next to the ``greenapi/`` folder), preferred so a
  developer's edits are used;
* the copy the build places in ``greenapi/_season1/`` (see ``setup.py``), used
  by an installed wheel outside the clone.
"""

from __future__ import annotations

import importlib.util
import sys
from functools import lru_cache
from pathlib import Path
from types import ModuleType

ANALYZER = "scripts/green-api-auto-discover.py"
ARCHITECTURE_RULES = "scripts/architecture_rules.py"
ADR_RULES = "scripts/adr_rules.py"
DASHBOARD_GENERATOR = "scripts/generate-dashboard.py"
DASHBOARD_TEMPLATE = "dashboard/index.save.html"
SPECTRAL_RULESET = ".spectral.yml"
THRESHOLD_FILE = "green-score-threshold.json"
ADR_TEMPLATES = "templates/adr"

SEASON1_FILES: tuple[str, ...] = (
    ANALYZER,
    ARCHITECTURE_RULES,
    ADR_RULES,
    DASHBOARD_GENERATOR,
    DASHBOARD_TEMPLATE,
    SPECTRAL_RULESET,
    THRESHOLD_FILE,
)

PACKAGE_DIR = Path(__file__).resolve().parent
PACKAGED_ROOT = PACKAGE_DIR / "_season1"


class Season1NotFoundError(RuntimeError):
    """Raised when neither the clone nor the packaged copy is complete."""


def _complete(root: Path) -> bool:
    return all((root / relative).is_file() for relative in SEASON1_FILES)


def clone_root() -> Path | None:
    """Return the repository root when this package runs from a clone."""

    candidate = PACKAGE_DIR.parent
    return candidate if _complete(candidate) else None


def season1_root() -> Path:
    """Return the root holding the season-1 files, clone first."""

    root = clone_root()
    if root is not None:
        return root
    if _complete(PACKAGED_ROOT):
        return PACKAGED_ROOT
    missing = [name for name in SEASON1_FILES if not (PACKAGE_DIR.parent / name).is_file()]
    raise Season1NotFoundError(
        "The season-1 analyzer files were not found next to the greenapi package "
        f"(missing: {', '.join(missing)}) nor in {PACKAGED_ROOT}. "
        "Reinstall the package or run greenapi from a full clone."
    )


def season1_file(relative: str) -> Path:
    return season1_root() / relative


def adr_templates_dir() -> Path:
    return season1_root() / ADR_TEMPLATES


@lru_cache(maxsize=1)
def load_adr_rules() -> ModuleType:
    """Load ``scripts/adr_rules.py`` by path: ``scripts/`` is not a package."""

    path = season1_file(ADR_RULES)
    name = "greenapi_season1_adr_rules"
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:  # pragma: no cover - defensive
        raise Season1NotFoundError(f"Cannot load {path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module
