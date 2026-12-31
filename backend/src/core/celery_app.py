# Origin: miWorkbench (Onegaishimas/miWorkbench) backend/src/core/celery_app.py @ c829a2cc
# Mode: adapt (docs/REUSE.md). Kept: explicit routes keyed on the full task name, because
# task_routes globs match the TASK NAME and a short name silently lands on the default queue;
# acks_late with prefetch 1. Changed: nine queues (ADR-006 and its amendments), the single
# `midataworks.<area>.<task>` prefix, exact names listed before globs, Beat runs the janitor.
"""Celery: nine queues, fully qualified task names, explicit routes (ADR-006; task 5.6).

The routing contract, enforced by ``tests/unit/test_task_routing.py`` against the LIVE registry:
- every task name starts with ``midataworks.``;
- every task resolves to the queue its area names;
- exact names (the two preview tasks) are matched before the globs, because
  ``midataworks.datajuicer.preview`` must reach ``datajuicer_preview`` and not ``datajuicer``.

The Data-Juicer tasks live in the Data-Juicer image (``src/operators/datajuicer/runner.py``) and
are not registered in this app; the backend sends them by name and this table routes them.
"""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from celery import Celery
from celery.signals import beat_init, task_prerun, worker_process_init, worker_ready
from kombu import Queue

from . import legacy_names, runtime_settings
from .config import get_settings

QUEUES: tuple[str, ...] = (
    "default",
    "curation",
    "labeling",
    "datajuicer",
    "publish",
    "preview",
    "datajuicer_preview",
    # ADR-010 amendment (2026-10-07): Data Designer's own image and queue, like Data-Juicer.
    "designer",
    # ADR-006 amendment (2026-10-16, operator decision D5): source imports on their own queue and
    # worker (concurrency 1), so two imports never block curation for the rest of an import (T-04).
    "imports",
)

#: Ordered: Celery takes the first matching entry, so exact names come before globs.
TASK_ROUTES: dict[str, dict[str, str]] = {
    # exact names first
    "midataworks.datajuicer.preview": {"queue": "datajuicer_preview"},
    "midataworks.preview.run": {"queue": "preview"},
    # feature 003 (FTASKS 12.1): named exactly, so no glob decides where a step runs
    "midataworks.operators.preview": {"queue": "preview"},
    # a failed preview's link_error (PII run G3, 2026-10-20): sent by the runner images
    "midataworks.operators.preview_failed": {"queue": "preview"},
    "midataworks.operators.step.curation": {"queue": "curation"},
    # ENH-006 D116 G8: a check operator over a whole version reads rows and calls no model
    "midataworks.operators.run_version_check": {"queue": "curation"},
    "midataworks.operators.step.labeling": {"queue": "labeling"},
    "midataworks.operators.step.finalize_datajuicer": {"queue": "curation"},
    "midataworks.operators.step.finalize_designer": {"queue": "labeling"},
    # feature 005 (FTDD 005 section 11): the lease Beat task is not labeling work
    "midataworks.labeling.renew_model_leases": {"queue": "default"},
    # feature 007 (FTDD 007 section 3): the Beat sweep is not model work
    "midataworks.generation.diversity_sweep": {"queue": "default"},
    # area globs
    "midataworks.datajuicer.*": {"queue": "datajuicer"},
    "midataworks.designer.*": {"queue": "designer"},
    "midataworks.preview.*": {"queue": "preview"},
    "midataworks.versions.version_orphan_sweeper": {"queue": "default"},
    "midataworks.sources.preview_hf": {"queue": "default"},
    "midataworks.sources.search_hf": {"queue": "default"},
    "midataworks.sources.import_source": {"queue": "imports"},
    "midataworks.versions.advance_build": {"queue": "curation"},
    "midataworks.versions.verify_rebuild": {"queue": "curation"},
    # feature 016 (FTDD 016 section 8.5): by exact name; no area glob matches midataworks.rules.*
    "midataworks.rules.derive_rule_set": {"queue": "curation"},
    "midataworks.curation.*": {"queue": "curation"},
    "midataworks.labeling.*": {"queue": "labeling"},
    # feature 007: generation runs and diversity reports call endpoints (ADR-006)
    "midataworks.generation.*": {"queue": "labeling"},
    "midataworks.publish.*": {"queue": "publish"},
    # feature 009 (FR-009.17): a send runs on the publish queue, beside 008's publishes
    "midataworks.detector_sets.run_mistudio_send": {"queue": "publish"},
    # feature 009 (decision 2026-10-07): Beat advances minimal-pair chains; it starts work only
    "midataworks.detector_sets.advance_minimal_pair_chains": {"queue": "default"},
    "midataworks.system.*": {"queue": "default"},
    "midataworks.selftest.*": {"queue": "default"},
    # feature 006 (FTDD 006 section 11): no model calls, short jobs
    "midataworks.calibration.compute_record": {"queue": "default"},
    # feature 018 (FTDD §8.5): the contract re-check runs cases through the runner; no model work
    "midataworks.code_rules.recheck_contract": {"queue": "default"},
}

#: Modules whose tasks the app registers. Celery imports these itself (``include=``), so a test
#: that reads the registry sees exactly what a worker would.
TASK_MODULES: tuple[str, ...] = (
    "src.workers.selftest_tasks",
    "src.workers.janitor",
    "src.workers.dispatch",
    "src.workers.approval_tasks",
    "src.workers.startup",
    "src.workers.version_build_tasks",
    "src.workers.source_tasks",
    "src.workers.operator_tasks",
    "src.workers.curation_tasks",
    "src.workers.publish_tasks",
    "src.workers.label_run_tasks",
    "src.workers.lease_tasks",
    "src.workers.calibration_tasks",
    "src.workers.detector_send_tasks",
    "src.workers.generation_tasks",
    "src.workers.diversity_tasks",
    "src.workers.minimal_pair_tasks",
    "src.workers.rule_tasks",  # feature 016: rule derivations
    "src.workers.code_rule_tasks",  # feature 018: the code-rule contract re-check
)

BEAT_SCHEDULE: dict[str, dict[str, Any]] = {
    # feature 018 (FR-018.31): stored code rules re-run their cases under a new contract minor
    "code-rule-contract-recheck": {
        "task": "midataworks.code_rules.recheck_contract",
        "schedule": timedelta(minutes=10),
    },
    "job-janitor": {
        "task": "midataworks.system.janitor",
        "schedule": timedelta(seconds=120),
    },
    "dispatch-queued-jobs": {
        "task": "midataworks.system.dispatch_queued",
        "schedule": timedelta(seconds=30),
    },
    "version-orphan-sweeper": {
        "task": "midataworks.versions.version_orphan_sweeper",
        "schedule": timedelta(hours=1),
    },
    # Feature 004: the backstop for a lost post_version message (FTDD 004 section 2.2).
    "curation-sweep-unaudited": {
        "task": "midataworks.curation.sweep_unaudited",
        "schedule": timedelta(seconds=60),
    },
    "expire-approvals": {
        "task": "midataworks.system.expire_approvals",
        "schedule": timedelta(minutes=5),
    },
    # feature 005 (FTDD 005 section 6.5): renew shared miServer leases, release memberless ones
    "renew-model-leases": {
        "task": "midataworks.labeling.renew_model_leases",
        "schedule": timedelta(minutes=5),
    },
    # feature 007: queue a diversity report for every version with generated rows and none
    "generation-diversity-sweep": {
        "task": "midataworks.generation.diversity_sweep",
        "schedule": timedelta(seconds=300),
    },
    # feature 009: each running minimal-pair chain moves to its next stage when one finishes
    "advance-minimal-pair-chains": {
        "task": "midataworks.detector_sets.advance_minimal_pair_chains",
        "schedule": timedelta(seconds=30),
    },
    # ENH-015 FR-5: unused client registrations (24 h) and expired codes and tokens
    "prune-mcp-auth": {
        "task": "midataworks.system.prune_mcp_auth",
        "schedule": timedelta(hours=1),
    },
    "prune-agent-requests": {
        "task": "midataworks.system.prune_agent_requests",
        "schedule": timedelta(days=1),
    },
}


def create_celery_app() -> Celery:
    settings = get_settings()
    app = Celery("midataworks", broker=settings.redis_url, backend=settings.redis_url)
    beat = dict(BEAT_SCHEDULE)
    beat["curation-sweep-unaudited"] = {
        **beat["curation-sweep-unaudited"],
        "schedule": timedelta(seconds=settings.curation_sweep_interval_s),
    }
    beat["generation-diversity-sweep"] = {
        **beat["generation-diversity-sweep"],
        "schedule": timedelta(seconds=settings.diversity_sweep_seconds),
    }
    beat["job-janitor"] = {
        **beat["job-janitor"],
        "schedule": timedelta(seconds=settings.janitor_interval_seconds),
    }
    app.conf.update(
        task_default_queue="default",
        task_queues=[Queue(name) for name in QUEUES],
        task_routes=TASK_ROUTES,
        task_acks_late=True,
        worker_prefetch_multiplier=1,
        task_serializer="json",
        accept_content=["json"],
        result_serializer="json",
        timezone="UTC",
        enable_utc=True,
        beat_schedule=beat,
        task_always_eager=settings.celery_task_always_eager,
        include=list(TASK_MODULES),
        broker_connection_retry_on_startup=True,
        # Never store task arguments with results: an argument could one day carry a secret
        # (001 FTDD section 8; asserted by tests/unit/test_task_routing.py).
        result_extended=False,
        result_expires=300,
    )
    return app


celery_app = create_celery_app()

# Feature 012: every task, in every worker process, starts with the runtime setting overrides as
# stored (tests/integration/test_runtime_settings_wiring.py fails when this line is removed).
task_prerun.connect(runtime_settings.on_task_prerun, weak=False)

# Feature 020 (FTID §7.2): every worker and beat records the old sibling environment names it read
# (T3-T6); tests/integration/test_legacy_names_store.py fails when any one line is removed.
worker_process_init.connect(legacy_names.on_worker_process_init, weak=False)
task_prerun.connect(legacy_names.on_task_prerun, weak=False)
worker_ready.connect(legacy_names.on_worker_ready, weak=False)
beat_init.connect(legacy_names.on_beat_init, weak=False)


def route_for(task_name: str) -> str:
    """The queue a task name resolves to, through Celery's own router."""
    router = celery_app.amqp.router
    route = router.route({}, task_name)
    queue = route.get("queue")
    name = getattr(queue, "name", queue)
    return str(name) if name else celery_app.conf.task_default_queue


def linked_signature(name: str, **options: Any) -> Any:
    """A callback signature whose queue is PINNED to this app's route for ``name``.

    A ``link`` or ``link_error`` is sent by the worker that ran the parent task, using THAT
    worker's Celery app. The Data-Juicer and Data Designer runners define their own apps, whose
    default queues are ``datajuicer`` and ``designer`` and which have no route for the backend's
    finalize and preview tasks — so an unpinned callback landed on the runner's own queue, where
    the task is unregistered, and was discarded. Every version build with a Data-Juicer step hung
    at ``running`` in production (2026-10-07, found by the first live Humicroedit build).
    """
    return celery_app.signature(name, queue=route_for(name), **options)
