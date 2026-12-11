"""One HTTP case per route the MCP tools or miWorkbench's relays call (023 FR-023.13; FTASKS 6.x).

``tests/integration/test_called_routes_answer.py`` runs every case: it builds the data the route
needs, sends the request through the real app, requires the case's status, and checks the answer
against the contract (explicitly, with the strict form, whatever mode the suite-wide validator is
in). The cases are split by router group into the modules below so they can be written apart; the
test module is ONE file, so CI's file shards run it whole.

A case:

- ``key``: the contract key, ``<METHOD> <OpenAPI path template>``;
- ``build``: an async function of a :class:`Ctx` that creates what the route needs (rows, files,
  fakes) and returns the :class:`Call` to send;
- ``statuses``: what the route must answer. A ``2xx``, or for an ``excluded`` route the documented
  answer (a file, or no body).
"""

from __future__ import annotations

import importlib
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import httpx
import pytest

#: The group modules, each defining ``CASES: list[Case]``.
GROUPS = (
    "detector_sets_and_core",
    "generation_and_labeling",
    "curation_and_versions",
    "sources_and_rules",
    "jlens_sets",  # feature 026
)

#: Routes miWorkbench's ``dataworks_*`` relays call that no miDataworks tool calls (DT6; re-read
#: against miWorkbench's ``backend/src/mcp_server/tools/dataworks.py`` at each build, FTASKS 6.1).
RELAYED_ONLY: frozenset[str] = frozenset({"GET /api/v1/detector-sets/{set_id}/sends"})

AGENT = {"X-Dataworks-Agent": "agent:dataworks-mcp"}


@dataclass(frozen=True)
class Call:
    method: str
    path: str
    json: Any = None
    params: dict[str, Any] | None = None
    files: Any = None
    data: Any = None
    headers: dict[str, str] | None = None


@dataclass
class Ctx:
    """What a case's ``build`` may use: the shared HTTP client (``tests/conftest.py`` ``client``,
    on a clean database), the private data volume, the stored operator name and ``monkeypatch``
    (for the sibling fakes)."""

    http: httpx.AsyncClient
    data_dir: Path
    operator_name: str
    monkeypatch: pytest.MonkeyPatch
    scratch: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class Case:
    key: str
    build: Callable[[Ctx], Awaitable[Call]]
    statuses: tuple[int, ...] = (200, 201, 202)
    note: str = ""


def all_cases() -> list[Case]:
    cases: list[Case] = []
    for name in GROUPS:
        module = importlib.import_module(f"{__name__}.{name}")
        cases.extend(module.CASES)
    return cases
