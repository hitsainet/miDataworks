"""The mirror's image build trusts THIS repository's CI (operator directive, 2026-10-20).

Before: every push ran the suite here, the sync published a snapshot straight away, and the
public mirror's image build waited for the mirror to run the same suite again (or, in some
repos, for nothing at all). After:

1. PRIVATE: `sync-to-clean.yml`'s `gate` job runs `.github/scripts/private_ci_gate.py`, which
   refuses unless every required CI workflow passed for the exact commit (Backend Tests
   including its `all-shards` aggregator). The `sync` job `needs` the gate, checks out the
   commit the gate passed, and stamps the snapshot with `Source-Commit:` and
   `Private-CI: passed` trailers.
2. MIRROR: `docker-images.yml`'s `build` needs a `private-ci` job that requires those
   trailers on the snapshot, and nothing in it waits on the mirror's own test runs.
3. ORDER: the sync job is serialised, and a branch sync never moves the mirror back to an
   older commit than the one it already holds.
4. GITOPS (2026-11-28): `sync-main-to-gitops-pilot.yml` waits for the same gate and merges
   exactly the commit it passed into gitops/pilot, the branch ArgoCD deploys from (§5).

Every assertion reads the parsed YAML or RUNS the step's script; none greps the text.
"""

from __future__ import annotations

import importlib.util
import json
import os
import re
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

yaml = pytest.importorskip("yaml")

# ── per-repository facts ─────────────────────────────────────────────────────────────
REPO_ROOT = Path(__file__).resolve().parents[3]
PRIVATE = "Onegaishimas/miDataworks"
# Workflows that run as CI here but deliberately do not gate the mirror, with the reason.
EXEMPT: dict[str, str] = {
    "docs-tests.yml": (
        "runs only the tests that read the private 0xcc/ chain, which never ships; "
        "the full suites run them too"
    ),
}
# ─────────────────────────────────────────────────────────────────────────────────────

WORKFLOWS = REPO_ROOT / ".github" / "workflows"
GATE_SCRIPT = REPO_ROOT / ".github" / "scripts" / "private_ci_gate.py"


def _load(name: str) -> dict:
    doc = yaml.safe_load((WORKFLOWS / name).read_text())
    doc["on"] = doc.pop(True, doc.get("on"))  # PyYAML reads the bare key `on` as boolean True
    return doc


def _runs_here(job: dict) -> bool:
    """False for a job that can only run on the public mirror."""
    cond = str(job.get("if", ""))
    return not (
        "github.repository" in cond and "hitsainet/" in cond and "Onegaishimas/" not in cond
    )


def _private_ci_workflows() -> set[str]:
    """Every workflow that is CI for main here: runs on a push to main AND on pull requests,
    with at least one job that runs in this repository."""
    out = set()
    for path in sorted(WORKFLOWS.glob("*.yml")):
        doc = _load(path.name)
        on = doc["on"] if isinstance(doc["on"], dict) else dict.fromkeys(doc["on"])
        if "pull_request" not in on or "push" not in on:
            continue
        branches = (on["push"] or {}).get("branches")
        if branches is not None and "main" not in branches:
            continue
        if any(_runs_here(j) for j in doc["jobs"].values()):
            out.add(path.name)
    return out - set(EXEMPT)


def _step(job: dict, name: str) -> dict:
    return next(s for s in job["steps"] if s.get("name") == name)


def _bash(script: str, cwd: Path, env: dict[str, str]) -> subprocess.CompletedProcess:
    full = {**os.environ, **env}
    return subprocess.run(
        ["bash", "-e", "-c", script], cwd=cwd, env=full, capture_output=True, text=True, check=False
    )


def _git(cwd: Path, *args: str) -> str:
    return subprocess.run(
        ["git", *args], cwd=cwd, check=True, capture_output=True, text=True
    ).stdout.strip()


# ── 1. the private gate ──────────────────────────────────────────────────────────────


def test_the_gate_requires_every_ci_workflow_that_runs_here():
    sync = _load("sync-to-clean.yml")
    gate = sync["jobs"]["gate"]
    required = {w.strip() for w in gate["env"]["REQUIRED_WORKFLOWS"].split() if w.strip()}
    assert required == _private_ci_workflows(), (
        "REQUIRED_WORKFLOWS must name every CI workflow that runs on main here (or EXEMPT it "
        "with a reason): a CI workflow left out can be red while its code reaches the mirror"
    )
    assert "backend-tests.yml" in required
    assert gate["permissions"].get("actions") == "read", "the gate lists runs and jobs"
    run = _step(gate, "Require private CI to have passed for this commit")
    assert run["run"].strip() == "python .github/scripts/private_ci_gate.py"
    assert run["env"]["SHA"] == "${{ github.sha }}"
    assert gate["outputs"]["sha"] == "${{ steps.gate.outputs.sha }}" and run["id"] == "gate"


def test_nothing_reaches_the_mirror_except_through_the_gate():
    jobs = _load("sync-to-clean.yml")["jobs"]
    pushers = {k for k, j in jobs.items() if "HITSAINET_SYNC" in json.dumps(j)}
    assert pushers == {"sync"}, f"only the gated job may hold the mirror token: {pushers}"
    needs = jobs["sync"]["needs"]
    assert needs == "gate" or "gate" in needs
    assert "always()" not in str(
        jobs["sync"].get("if", "")
    ), "always() would run the sync over a failed gate"


def test_the_sync_publishes_the_commit_the_gate_passed():
    sync = _load("sync-to-clean.yml")["jobs"]["sync"]
    checkout = next(
        s for s in sync["steps"] if str(s.get("uses", "")).startswith("actions/checkout")
    )
    assert checkout["with"]["ref"] == "${{ needs.gate.outputs.sha }}"
    snap = _step(sync, "Build the orphan snapshot")
    assert snap["env"]["SOURCE_SHA"] == "${{ needs.gate.outputs.sha }}"
    for step in sync["steps"]:
        assert "GITHUB_SHA" not in step.get("run", ""), (
            f"{step.get('name')}: GITHUB_SHA names the triggering commit, "
            "not necessarily the gated one"
        )


def test_the_sync_is_serialised_and_never_moves_the_mirror_backwards():
    sync = _load("sync-to-clean.yml")["jobs"]["sync"]
    conc = sync["concurrency"]
    assert conc["group"] and conc["cancel-in-progress"] is False
    names = [s.get("name") for s in sync["steps"]]
    order = names.index("Never move the mirror backwards")
    assert sync["steps"][order]["id"] == "order"
    for step in sync["steps"][order + 1 :]:
        assert "steps.order.outputs.publish != 'false'" in str(step.get("if", "")), (
            f"{step.get('name')} runs even when the ordering check said "
            "an older commit must not publish"
        )


# ── 2. the snapshot's trailers and the mirror's trust check, end to end ─────────────


@pytest.fixture
def source_repo(tmp_path):
    repo = tmp_path / "src"
    repo.mkdir()
    _git(repo, "init", "-q", "-b", "main")
    (repo / "VERSION").write_text("0.5.0\n")
    (repo / "pyproject.toml").write_text('[project]\nname = "x"\nversion = "0.5.0"\n')
    (repo / "README.md").write_text("x\n")
    _git(repo, "add", "-A")
    _git(repo, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "source")
    return repo


def _mirror_check() -> str:
    job = _load("docker-images.yml")["jobs"]["private-ci"]
    return _step(job, "Require the private repo's CI verdict")["run"]


def test_a_snapshot_the_sync_builds_passes_the_mirror_check(source_repo):
    source_sha = _git(source_repo, "rev-parse", "HEAD")
    snap = _step(_load("sync-to-clean.yml")["jobs"]["sync"], "Build the orphan snapshot")
    built = _bash(snap["run"], source_repo, {"SOURCE_SHA": source_sha})
    assert built.returncode == 0, built.stdout + built.stderr
    head = _git(source_repo, "rev-parse", "HEAD")
    trailers = _git(source_repo, "log", "-1", "--format=%(trailers:only,unfold)")
    assert f"Source-Commit: {source_sha}" in trailers and "Private-CI: passed" in trailers

    ok = _bash(_mirror_check(), source_repo, {"GITHUB_SHA": head})
    assert ok.returncode == 0, ok.stdout + ok.stderr


@pytest.mark.parametrize(
    "message",
    [
        "snapshot with no trailers",
        "snapshot\n\nSource-Commit: " + "a" * 40 + "\nPrivate-CI: failed",
        "snapshot\n\nPrivate-CI: passed",
        "snapshot\n\nSource-Commit: abc1234\nPrivate-CI: passed",
    ],
)
def test_the_mirror_refuses_a_commit_without_the_verdict(source_repo, message):
    _git(
        source_repo,
        "-c",
        "user.name=t",
        "-c",
        "user.email=t@t",
        "commit",
        "-q",
        "--allow-empty",
        "-m",
        message,
    )
    head = _git(source_repo, "rev-parse", "HEAD")
    res = _bash(_mirror_check(), source_repo, {"GITHUB_SHA": head})
    assert res.returncode != 0, f"accepted {message!r}: {res.stdout}"


def test_the_mirror_build_trusts_the_trailer_not_its_own_test_runs():
    doc = _load("docker-images.yml")
    jobs = doc["jobs"]
    trust = jobs["private-ci"]
    assert not _runs_here(trust), "the trust check belongs to the mirror"
    build = jobs["build"]
    needs = build["needs"] if isinstance(build["needs"], list) else [build["needs"]]
    assert "private-ci" in needs
    assert "always()" not in str(
        build.get("if", "")
    ), "always() would build over a failed trust check"
    for name, job in jobs.items():
        perms = job.get("permissions") or {}
        assert (
            perms.get("actions") is None
        ), f"{name} can read workflow runs - nothing here should wait on tests"
        for step in job.get("steps", []):
            run = step.get("run", "")
            assert (
                "/actions/runs" not in run and "Backend Tests" not in run
            ), f"{name}/{step.get('name')} still waits on the mirror's own test runs"


# ── 3. the shards and their aggregator ───────────────────────────────────────────────


def _shard_jobs(doc: dict) -> dict[str, dict]:
    return {
        k: j
        for k, j in doc["jobs"].items()
        if "shard" in ((j.get("strategy") or {}).get("matrix") or {})
    }


def test_every_shard_job_runs_one_slice_of_n_and_the_aggregator_needs_them_all():
    doc = _load("backend-tests.yml")
    shards = _shard_jobs(doc)
    assert shards, "Backend Tests is not sharded"
    for name, job in shards.items():
        values = job["strategy"]["matrix"]["shard"]
        n = len(values)
        assert values == list(range(1, n + 1)), f"{name}: shards must be 1..{n}, got {values}"
        assert (
            job["env"]["CI_SHARD"] == f"${{{{ matrix.shard }}}}/{n}"
        ), f"{name}: CI_SHARD disagrees with the matrix"
        assert job["strategy"].get("fail-fast") is False
    agg = doc["jobs"]["all-shards"]
    needs = agg["needs"] if isinstance(agg["needs"], list) else [agg["needs"]]
    assert set(needs) == set(shards), "the aggregator must need every shard job"
    assert "always()" in str(
        agg.get("if", "")
    ), "a skipped aggregator reads as neither pass nor fail"


@pytest.mark.parametrize(
    "results, ok",
    [
        ({"a": "success", "b": "success"}, True),
        ({"a": "success", "b": "failure"}, False),
        ({"a": "success", "b": "cancelled"}, False),
        ({"a": "skipped"}, False),
        ({}, False),
    ],
)
def test_the_aggregator_passes_only_when_every_shard_passed(tmp_path, results, ok):
    agg = _load("backend-tests.yml")["jobs"]["all-shards"]
    step = _step(agg, "Require every shard to have passed")
    needs = json.dumps({k: {"result": v, "outputs": {}} for k, v in results.items()})
    res = _bash(step["run"], tmp_path, {"RESULTS": needs})
    assert (res.returncode == 0) is ok, res.stdout + res.stderr


# ── 4. the gate script's decisions ───────────────────────────────────────────────────


def _gate_module():
    spec = importlib.util.spec_from_file_location("private_ci_gate", GATE_SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class _Api:
    """A fake of the three GitHub endpoints the gate reads."""

    def __init__(self, by_sha=None, history=None, jobs=None):
        self.by_sha = by_sha or []  # list of successive answers for head_sha=<sha>
        self.history = history or []
        self.jobs = jobs or {}
        self.calls = 0

    def __call__(self, path: str):
        if "/jobs?" in path:
            run_id = int(path.split("/runs/")[1].split("/")[0])
            return {"jobs": self.jobs.get(run_id, [])}
        if "head_sha=" in path:
            answer = self.by_sha[min(self.calls, len(self.by_sha) - 1)] if self.by_sha else []
            self.calls += 1
            return {"workflow_runs": answer}
        return {"workflow_runs": self.history}


def _run(i, sha, status="completed", conclusion="success", event="push"):
    return {
        "id": i,
        "head_sha": sha,
        "status": status,
        "conclusion": conclusion,
        "event": event,
        "created_at": f"2026-10-20T00:00:{i:02d}Z",
        "run_attempt": 1,
    }


@pytest.fixture
def history_repo(tmp_path):
    """main: A (tests passed) -> B (docs only) -> C (touches the tested path)."""
    repo = tmp_path / "repo"
    (repo / ".github" / "workflows").mkdir(parents=True)
    _git(repo, "init", "-q", "-b", "main")
    (repo / ".github" / "workflows" / "filtered.yml").write_text(
        "name: F\non:\n  push:\n    branches: [main]\n    paths: ['src/**']\n"
        "jobs:\n  t: {runs-on: x, steps: []}\n"
    )
    (repo / ".github" / "workflows" / "sharded.yml").write_text(
        "name: S\non:\n  push:\n    branches: [main]\njobs:\n  t: {runs-on: x, steps: []}\n"
        "  all-shards:\n    name: all shards\n    needs: [t]\n    runs-on: x\n    steps: []\n"
    )
    (repo / "src").mkdir()
    shas = []
    for name, path in (("A", "src/a.py"), ("B", "docs.md"), ("C", "src/c.py")):
        (repo / path).write_text(name)
        _git(repo, "add", "-A")
        _git(repo, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", name)
        shas.append(_git(repo, "rev-parse", "HEAD"))
    return SimpleNamespace(repo=repo, a=shas[0], b=shas[1], c=shas[2])


def _gate(mod, repo, sha, api):
    return mod.Gate(
        "o/r",
        sha,
        repo,
        get=api,
        sleep=lambda s: None,
        clock=iter(range(0, 10**6, 60)).__next__,
        timeout=600,
        grace=120,
        interval=30,
    )


def test_gate_passes_a_green_run_for_the_commit(history_repo):
    mod = _gate_module()
    h = history_repo
    ok, msg = _gate(mod, h.repo, h.c, _Api(by_sha=[[_run(1, h.c)]])).check("filtered.yml")
    assert ok, msg


def test_gate_waits_for_a_running_run_then_passes(history_repo):
    mod = _gate_module()
    h = history_repo
    api = _Api(
        by_sha=[
            [_run(1, h.c, "in_progress", None)],
            [_run(1, h.c, "in_progress", None)],
            [_run(1, h.c)],
        ]
    )
    ok, msg = _gate(mod, h.repo, h.c, api).check("filtered.yml")
    assert ok and api.calls == 3, msg


@pytest.mark.parametrize("conclusion", ["failure", "cancelled", "timed_out"])
def test_gate_refuses_a_red_run_for_the_commit(history_repo, conclusion):
    mod = _gate_module()
    h = history_repo
    ok, msg = _gate(mod, h.repo, h.c, _Api(by_sha=[[_run(1, h.c, conclusion=conclusion)]])).check(
        "filtered.yml"
    )
    assert not ok and conclusion in msg


def test_gate_ignores_a_pull_request_run(history_repo):
    mod = _gate_module()
    h = history_repo
    ok, _ = _gate(mod, h.repo, h.c, _Api(by_sha=[[_run(1, h.c, event="pull_request")]])).check(
        "filtered.yml"
    )
    assert not ok


def test_gate_requires_the_all_shards_job(history_repo):
    mod = _gate_module()
    h = history_repo
    run = _run(7, h.c)
    no_agg = _Api(by_sha=[[run]], jobs={7: [{"name": "t", "conclusion": "success"}]})
    assert not _gate(mod, h.repo, h.c, no_agg).check("sharded.yml")[0]
    red_agg = _Api(by_sha=[[run]], jobs={7: [{"name": "all shards", "conclusion": "failure"}]})
    assert not _gate(mod, h.repo, h.c, red_agg).check("sharded.yml")[0]
    green = _Api(by_sha=[[run]], jobs={7: [{"name": "all shards", "conclusion": "success"}]})
    assert _gate(mod, h.repo, h.c, green).check("sharded.yml")[0]


def test_gate_falls_back_only_when_the_tested_paths_are_unchanged(history_repo):
    mod = _gate_module()
    h = history_repo
    # B touched only docs: no run of the filtered workflow, and A passed with identical src/.
    ok, msg = _gate(mod, h.repo, h.b, _Api(history=[_run(1, h.a)])).check("filtered.yml")
    assert ok and h.a in msg, msg
    # C changed src/ since A: A's verdict does not cover it.
    ok, _ = _gate(mod, h.repo, h.c, _Api(history=[_run(1, h.a)])).check("filtered.yml")
    assert not ok
    # A newer commit that is NOT an ancestor never vouches for an older one - even when, as
    # B here, its tested paths are identical: only the ancestry rule refuses this one.
    ok, _ = _gate(mod, h.repo, h.a, _Api(history=[_run(2, h.b)])).check("filtered.yml")
    assert not ok


def test_gate_refuses_a_missing_run_for_an_unfiltered_workflow(history_repo):
    mod = _gate_module()
    h = history_repo
    api = _Api(history=[_run(1, h.b)], jobs={1: [{"name": "all shards", "conclusion": "success"}]})
    ok, msg = _gate(mod, h.repo, h.c, api).check("sharded.yml")
    assert not ok and "no path filter" in msg


def test_gate_refuses_an_empty_requirement(monkeypatch):
    mod = _gate_module()
    monkeypatch.setenv("GITHUB_REPOSITORY", "o/r")
    monkeypatch.setenv("SHA", "a" * 40)
    monkeypatch.setenv("REQUIRED_WORKFLOWS", "  \n")
    assert mod.main() == 1


# ── 5. the gitops sync is gated too (2026-11-28; miServer ENH-011 SV-1) ──────────────
#
# `sync-main-to-gitops-pilot.yml` merges main into the branch ArgoCD deploys from. Until
# 2026-11-28 it ran on every push with no `needs:` and merged whatever `origin/main` was, so a
# manifest change reached the cluster while its CI was red (it happened in miForge that day).
# It now waits for the same gate as the mirror and merges exactly the commit the gate passed.
# Every assertion reads the parsed workflow or RUNS its steps.

GITOPS = "sync-main-to-gitops-pilot.yml"
GATE_RUN = "python .github/scripts/private_ci_gate.py"
GITOPS_PIN = "k8s/base/.argocd-source-midataworks.yaml"


def _gate_job_names(jobs: dict) -> set[str]:
    """Jobs that run the private CI gate script."""
    return {
        k
        for k, j in jobs.items()
        if any((s.get("run") or "").strip() == GATE_RUN for s in j.get("steps", []))
    }


def _needs(job: dict) -> list[str]:
    needs = job.get("needs") or []
    return [needs] if isinstance(needs, str) else list(needs)


def _gitops_gate_name() -> str:
    jobs = _load(GITOPS)["jobs"]
    gates = _gate_job_names(jobs)
    assert len(gates) == 1, f"the gitops sync must have exactly one private-CI gate job: {gates}"
    return next(iter(gates))


def _required(job: dict) -> set[str]:
    return {w.strip() for w in job["env"]["REQUIRED_WORKFLOWS"].split() if w.strip()}


def test_the_gitops_sync_needs_a_gate_that_requires_private_ci():
    doc = _load(GITOPS)
    jobs = doc["jobs"]
    name = _gitops_gate_name()
    gate = jobs[name]
    assert "backend-tests.yml" in _required(gate)
    mirror = _load("sync-to-clean.yml")["jobs"]["gate"]
    assert _required(gate) == _required(mirror) == _private_ci_workflows(), (
        "the gitops gate requires the same CI as the mirror's gate: what may not reach the "
        "mirror may not reach the cluster either"
    )
    assert gate["permissions"].get("actions") == "read", "the gate lists runs and jobs"
    assert gate["permissions"].get("contents") != "write", "the gate only reads"
    run = _step(gate, "Require private CI to have passed for this commit")
    assert run["run"].strip() == GATE_RUN and run["id"] == "gate"
    assert gate["outputs"]["sha"] == "${{ steps.gate.outputs.sha }}"
    assert str(gate.get("if", "")) == str(
        jobs["sync"].get("if", "")
    ), "the gate and the sync run in the same (private) repository"
    # The only job that can write is `sync`, and it cannot start without the gate.
    assert (doc.get("permissions") or {}).get("contents") != "write", "workflow default writes"
    writers = {
        k for k, j in jobs.items() if (j.get("permissions") or {}).get("contents") == "write"
    }
    assert writers == {"sync"}, writers
    assert name in _needs(jobs["sync"]), "sync must `needs:` the gate"
    cond = str(jobs["sync"].get("if", ""))
    assert not any(
        f in cond for f in ("always()", "failure()", "cancelled()")
    ), f"sync would run over a failed gate: {cond}"
    on = doc["on"]
    assert set(on) == {"push", "workflow_dispatch"} and on["push"]["branches"] == ["main"], on
    assert doc["concurrency"]["cancel-in-progress"] is False, "syncs run one at a time, in order"


_EXPR = re.compile(
    r"\$\{\{\s*(?P<ctx>[\w.]+)\s*==\s*'(?P<lit>[^']*)'\s*&&\s*(?P<then>[\w.]+)\s*\|\|\s*"
    r"'(?P<else>[^']*)'\s*\}\}"
)


def _eval_ref(expr: str, ctx: dict[str, str]) -> str:
    """Evaluate the one expression shape the gate's checkout ref may use (`a == 'x' && b || 'y'`),
    or return a plain ref unchanged; anything else fails the test, so a new shape is looked at."""
    if "${{" not in expr:
        return expr
    m = _EXPR.fullmatch(expr.strip())
    assert m, f"unsupported checkout ref expression: {expr!r}"
    if ctx[m["ctx"]] == m["lit"] and ctx[m["then"]]:
        return ctx[m["then"]]
    return m["else"]


@pytest.mark.parametrize("event", ["push", "workflow_dispatch"])
def test_the_gitops_gate_gates_the_pushed_commit_or_mains_head_on_a_dispatch(tmp_path, event):
    gate = _load(GITOPS)["jobs"][_gitops_gate_name()]
    checkout = next(
        s for s in gate["steps"] if str(s.get("uses", "")).startswith("actions/checkout")
    )
    assert checkout["with"]["fetch-depth"] == 0, "the path-filter fallback reads ancestry"
    run = _step(gate, "Require private CI to have passed for this commit")
    assert run["env"]["SHA"] == "${{ steps.target.outputs.sha }}", run["env"]["SHA"]
    target = next(s for s in gate["steps"] if s.get("id") == "target")
    names = [s.get("name") for s in gate["steps"]]
    assert names.index(target["name"]) < names.index(run["name"])
    # A repository whose main has moved on past the pushed commit, with a side branch that a
    # dispatch could be started from.
    repo = tmp_path / "r"
    repo.mkdir()
    _git(repo, "init", "-q", "-b", "main")
    commit = ("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "--allow-empty", "-m")
    _git(repo, *commit, "pushed")
    pushed = _git(repo, "rev-parse", "HEAD")
    _git(repo, "checkout", "-q", "-b", "side")
    _git(repo, *commit, "side")
    side = _git(repo, "rev-parse", "HEAD")
    _git(repo, "checkout", "-q", "main")
    _git(repo, *commit, "main head")
    head = _git(repo, "rev-parse", "HEAD")
    # On a push github.sha is the pushed commit; on a dispatch it is the dispatching ref's head.
    ctx = {"github.event_name": event, "github.sha": pushed if event == "push" else side}
    ref = _eval_ref(str(checkout["with"]["ref"]), ctx)
    _git(repo, "checkout", "-q", ref)
    out = tmp_path / "out"
    out.write_text("")
    res = _bash(target["run"], repo, {"GITHUB_OUTPUT": str(out)})
    assert res.returncode == 0, res.stdout + res.stderr
    want = pushed if event == "push" else head
    assert out.read_text().strip() == f"sha={want}", (event, ref)


def _gated_ref_forms(step: dict, gate: str) -> set[str]:
    """The spellings by which a step's script can name the gated commit."""
    expr = f"${{{{ needs.{gate}.outputs.sha }}}}"
    forms = {expr}
    for var, value in (step.get("env") or {}).items():
        if value == expr:
            forms |= {f'"${var}"', f'"${{{var}}}"', f'"${var}:', f'"${{{var}}}:'}
            forms |= {f'"${{{var}}}^{{commit}}"'}  # the backwards step's "is it a commit" check
    return forms


def _commands(script: str) -> list[str]:
    """The script's commands, with backslash continuations joined."""
    return [c.strip() for c in script.replace("\\\n", " ").splitlines() if c.strip()]


def test_every_merge_and_converge_in_the_gitops_sync_reads_the_gated_sha():
    jobs = _load(GITOPS)["jobs"]
    gate = _gitops_gate_name()
    sync = jobs["sync"]
    seen = {"merge": 0, "converge": 0, "merge-base": 0, "drop": 0, "verify": 0}
    for step in sync["steps"]:
        forms = _gated_ref_forms(step, gate)
        for cmd in _commands(step.get("run") or ""):
            if cmd.startswith("#"):
                continue
            kind = None
            if "git merge-base" in cmd:
                kind = "merge-base"
            elif "git merge " in cmd:
                kind = "merge"
            elif "git checkout " in cmd and " -- ." in cmd:
                kind = "converge"
            elif "git cat-file -e" in cmd and "^{commit}" in cmd:
                kind = "verify"
            elif "git cat-file -e" in cmd:
                kind = "drop"
            if kind is None:
                continue
            seen[kind] += 1
            assert "origin/main" not in cmd, f"{step.get('name')}: reads origin/main: {cmd}"
            assert any(
                f in cmd for f in forms
            ), f"{step.get('name')}: {kind} does not read needs.{gate}.outputs.sha: {cmd}"
        assert "GITHUB_SHA" not in (step.get("run") or "") and "github.sha" not in json.dumps(
            step
        ), f"{step.get('name')}: the triggering commit is not necessarily the gated one"
    assert all(seen.values()), seen


# ── the gitops sync, run end to end against a local origin ───────────────────────────


def _commit(repo: Path, msg: str, files: dict[str, str]) -> str:
    for rel, text in files.items():
        (repo / rel).parent.mkdir(parents=True, exist_ok=True)
        (repo / rel).write_text(text)
    _git(repo, "add", "-A")
    _git(repo, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", msg)
    return _git(repo, "rev-parse", "HEAD")


@pytest.fixture
def gitops_origin(tmp_path):
    """origin: main A -> B -> C (C deletes a file); gitops/pilot = A + an image pin + drift: a
    gitops/pilot-only file, and an incident hand-edit of a file main has (`config.yaml`), which
    main does not change until a test adds D."""
    origin = tmp_path / "origin.git"
    _git(tmp_path, "init", "-q", "--bare", "-b", "main", str(origin))
    dev = tmp_path / "dev"
    _git(tmp_path, "clone", "-q", str(origin), str(dev))
    _git(dev, "checkout", "-q", "-b", "main")
    a = _commit(
        dev,
        "A",
        {
            "k8s/base/app.yaml": "image: v1\n",
            "k8s/base/config.yaml": "LOG_LEVEL: info\n",
            "old.txt": "x\n",
        },
    )
    _git(dev, "checkout", "-q", "-b", "gitops/pilot")
    _commit(dev, "pin", {GITOPS_PIN: "pinned: digest-1\n", "pilot-only.txt": "drift\n"})
    _commit(dev, "incident hand-edit", {"k8s/base/config.yaml": "LOG_LEVEL: debug\n"})
    _git(dev, "checkout", "-q", "main")
    b = _commit(dev, "B", {"k8s/base/app.yaml": "image: v2\n"})
    (dev / "old.txt").unlink()
    c = _commit(dev, "C", {"k8s/base/app.yaml": "image: v3\n"})
    _git(dev, "push", "-q", "origin", "main", "gitops/pilot")
    return SimpleNamespace(origin=origin, tmp=tmp_path, dev=dev, a=a, b=b, c=c)


def _eval_if(cond: str, outputs: dict[str, dict[str, str]]) -> bool:
    """The few step conditions the gitops sync may use: `steps.X.outputs.Y != 'Z'` joined by &&."""
    if not cond:
        return True
    ok = True
    for part in str(cond).replace("${{", "").replace("}}", "").split("&&"):
        m = re.fullmatch(r"\s*steps\.(\w+)\.outputs\.(\w+)\s*(!=|==)\s*'([^']*)'\s*", part)
        assert m, f"unsupported step condition in the gitops sync: {cond!r}"
        sid, key, op, val = m.groups()
        got = outputs.get(sid, {}).get(key, "")
        ok &= (got != val) if op == "!=" else (got == val)
    return ok


def _run_gitops_sync(env, sha: str, label: str, before_push=None):
    """Run every `run:` step of the sync job, in order, the way Actions would. `before_push`
    runs just before the push step (to make Image Updater win the race)."""
    jobs = _load(GITOPS)["jobs"]
    gate = _gitops_gate_name()
    sync = jobs["sync"]
    work = env.tmp / f"run-{label}"
    _git(env.tmp, "clone", "-q", str(env.origin), str(work))
    _git(work, "checkout", "-q", "gitops/pilot")
    expr = f"${{{{ needs.{gate}.outputs.sha }}}}"
    outputs: dict[str, dict[str, str]] = {}
    log = []
    job_env = {k: str(v) for k, v in (sync.get("env") or {}).items()}
    for step in sync["steps"]:
        if "run" not in step:
            continue
        cond = str(step.get("if", ""))
        assert not any(
            f in cond for f in ("always()", "failure()", "cancelled()")
        ), f"{step.get('name')} would run after a failed step"
        if not _eval_if(cond, outputs):
            log.append((step.get("name"), "skipped", ""))
            continue
        if before_push and str(step.get("name", "")).startswith("Push"):
            before_push()
        out = env.tmp / f"out-{label}-{len(log)}"
        out.write_text("")
        step_env = dict(job_env)
        step_env |= {k: (sha if v == expr else str(v)) for k, v in (step.get("env") or {}).items()}
        step_env["GITHUB_OUTPUT"] = str(out)
        res = _bash(step["run"].replace(expr, sha), work, step_env)
        if step.get("id"):
            outputs[step["id"]] = dict(
                line.split("=", 1) for line in out.read_text().splitlines() if "=" in line
            )
        log.append((step.get("name"), res.returncode, res.stdout + res.stderr))
        if res.returncode != 0:
            return SimpleNamespace(ok=False, log=log, work=work)
    return SimpleNamespace(ok=True, log=log, work=work)


def _pilot_tree(env) -> dict[str, str]:
    check = env.tmp / f"check-{len(list(env.tmp.iterdir()))}"
    _git(env.tmp, "clone", "-q", "-b", "gitops/pilot", str(env.origin), str(check))
    return {
        str(p.relative_to(check)): p.read_text()
        for p in check.rglob("*")
        if p.is_file() and ".git" not in p.relative_to(check).parts
    }


def _pilot_head(env) -> str:
    return _git(env.tmp, "--git-dir", str(env.origin), "rev-parse", "gitops/pilot")


def _held(env, sha: str) -> bool:
    """True when `sha` (by hash) is an ancestor of origin's gitops/pilot."""
    cmd = ["git", "--git-dir", str(env.origin), "merge-base", "--is-ancestor", sha, "gitops/pilot"]
    return subprocess.run(cmd, capture_output=True, check=False).returncode == 0


def _step_names() -> list[str]:
    return [s.get("name") for s in _load(GITOPS)["jobs"]["sync"]["steps"]]


def _image_updater_wins(env, digest: str):
    """A callable that pushes an Image Updater pin commit to origin's gitops/pilot."""
    updater = env.tmp / f"image-updater-{digest}"

    def push():
        _git(env.tmp, "clone", "-q", "-b", "gitops/pilot", str(env.origin), str(updater))
        _commit(updater, "build: automatic update", {GITOPS_PIN: f"pinned: {digest}\n"})
        _git(updater, "push", "-q", "origin", "gitops/pilot")

    push.repo = updater
    return push


def test_the_gitops_sync_merges_the_gated_commit_not_mains_head(gitops_origin):
    env = gitops_origin
    # main's head is C, but the gate passed B: gitops/pilot must hold B's manifests, not C's.
    res = _run_gitops_sync(env, env.b, "b")
    assert res.ok, res.log
    tree = _pilot_tree(env)
    assert tree["k8s/base/app.yaml"] == "image: v2\n", "merged something other than the gated B"
    assert tree["old.txt"] == "x\n", "C's deletion arrived although only B was gated"
    assert (
        tree[GITOPS_PIN] == "pinned: digest-1\n"
    ), "the image pin file is the pinner's, not main's"
    assert "pilot-only.txt" not in tree, "gitops/pilot-only drift survived the converge"
    assert _held(env, env.b)
    # Then C is gated: forward moves work, and converge drops what C deleted.
    res = _run_gitops_sync(env, env.c, "c")
    assert res.ok, res.log
    tree = _pilot_tree(env)
    assert tree["k8s/base/app.yaml"] == "image: v3\n" and "old.txt" not in tree
    assert tree[GITOPS_PIN] == "pinned: digest-1\n"


def test_the_gitops_sync_never_moves_gitops_pilot_backwards(gitops_origin):
    env = gitops_origin
    assert _run_gitops_sync(env, env.c, "c").ok
    before = _pilot_head(env)
    # A gate for the older A finishes after C was merged (out of order): refuse, loudly.
    res = _run_gitops_sync(env, env.a, "a")
    assert not res.ok, f"the sync accepted an older commit than one it already merged: {res.log}"
    failed = res.log[-1]
    assert "backwards" in failed[2], failed
    names = _step_names()
    assert names.index(failed[0]) < names.index(
        next(n for n in names if n and n.startswith("Merge"))
    ), "the ordering check must run before the merge"
    assert _pilot_head(env) == before, "gitops/pilot moved"
    tree = _pilot_tree(env)
    assert tree["k8s/base/app.yaml"] == "image: v3\n" and "old.txt" not in tree
    # Re-running the commit already merged is a no-op, not a failure.
    res = _run_gitops_sync(env, env.c, "c-again")
    assert res.ok, res.log
    ran = [str(n) for n, rc, _ in res.log if rc != "skipped"]
    assert not any(n.startswith(("Merge", "Converge", "Push")) for n in ran), ran
    assert _pilot_head(env) == before


def test_the_gitops_sync_refuses_when_the_gate_named_no_commit(gitops_origin):
    env = gitops_origin
    before = _pilot_head(env)
    res = _run_gitops_sync(env, "", "empty")
    assert not res.ok, res.log
    names = _step_names()
    merge = next(n for n in names if n and n.startswith("Merge"))
    assert names.index(res.log[-1][0]) < names.index(merge), res.log
    assert "named no commit" in res.log[-1][2], res.log[-1]
    assert _pilot_head(env) == before


@pytest.mark.parametrize("sha", ["0" * 40, "not-a-commit"])
def test_the_gitops_sync_refuses_a_sha_it_does_not_hold_by_name(gitops_origin, sha):
    """Train D-2 review: the hash half of "Never move gitops/pilot backwards" reads the sha inside
    process substitutions, whose failures `set -e` never sees, so an unknown sha read as "nothing
    newer" and only a later command's error stopped the run. The step names the refusal itself,
    before the merge, and gitops/pilot does not move."""
    env = gitops_origin
    before = _pilot_head(env)
    res = _run_gitops_sync(env, sha, f"unknown-{sha[:4]}")
    assert not res.ok, res.log
    assert res.log[-1][0] == "Never move gitops/pilot backwards", res.log[-1]
    assert "is not a commit this checkout holds" in res.log[-1][2], res.log[-1]
    assert _pilot_head(env) == before


def test_the_gitops_sync_survives_a_race_with_image_updater(gitops_origin):
    """Image Updater pushes a new pin between the sync's merge and its push: the push is
    refused, the retry merges the pin commit in and pushes, and both writes survive."""
    env = gitops_origin
    wins = _image_updater_wins(env, "digest-2")
    res = _run_gitops_sync(env, env.b, "race", before_push=wins)
    assert res.ok, res.log
    push = res.log[-1]
    assert push[0].startswith("Push") and "attempt 1 failed" in push[2], push
    tree = _pilot_tree(env)
    assert tree[GITOPS_PIN] == "pinned: digest-2\n", "the sync overwrote Image Updater's new pin"
    assert tree["k8s/base/app.yaml"] == "image: v2\n", "the gated B did not land"
    assert "pilot-only.txt" not in tree
    assert _held(env, _git(wins.repo, "rev-parse", "HEAD")), "Image Updater's commit was dropped"


def test_the_gitops_sync_never_moves_backwards_after_a_race(gitops_origin):
    """The push retry used to rebase, which re-created C under a new hash; a later re-run of B's
    older run then converged B's manifests back over C's (miForge e6af8991 reproduced it,
    2026-11-28). The retry now merges, so C stays an ancestor BY HASH and the re-run is refused."""
    env = gitops_origin
    res = _run_gitops_sync(env, env.c, "c", before_push=_image_updater_wins(env, "digest-2"))
    assert res.ok and "attempt 1 failed" in res.log[-1][2], res.log
    assert _held(env, env.c), "the push retry flattened the merge: C is no longer held by hash"
    before = _pilot_head(env)
    res = _run_gitops_sync(env, env.b, "b-rerun")
    assert not res.ok, f"an older gated commit converged after a race: {res.log}"
    assert res.log[-1][0] == "Never move gitops/pilot backwards", res.log[-1]
    assert "backwards" in res.log[-1][2] and env.c in res.log[-1][2], res.log[-1]
    assert _pilot_head(env) == before, "gitops/pilot moved"
    tree = _pilot_tree(env)
    assert tree["k8s/base/app.yaml"] == "image: v3\n" and "old.txt" not in tree
    assert tree[GITOPS_PIN] == "pinned: digest-2\n"
    # The newest commit is still accepted after the race (no spurious refusal).
    assert _run_gitops_sync(env, env.c, "c-again").ok
    assert _pilot_tree(env)["k8s/base/app.yaml"] == "image: v3\n"


def test_the_gitops_sync_keeps_the_gated_content_over_a_concurrent_hand_edit(gitops_origin):
    """A hand-edit of a manifest pushed to gitops/pilot during the race (with a new pin): the
    retry's merge keeps the gated, converged content on the conflict (`-X ours`, as the old
    rebase's `-X theirs` did) and still takes Image Updater's pin (miForge ab051f5a)."""
    env = gitops_origin
    editor = env.tmp / "hand-edit"

    def hand_edit_and_pin():
        _git(env.tmp, "clone", "-q", "-b", "gitops/pilot", str(env.origin), str(editor))
        _commit(
            editor,
            "incident: hot image",
            {"k8s/base/app.yaml": "image: hotfix\n", GITOPS_PIN: "pinned: digest-2\n"},
        )
        _git(editor, "push", "-q", "origin", "gitops/pilot")

    res = _run_gitops_sync(env, env.b, "b", before_push=hand_edit_and_pin)
    assert res.ok and "attempt 1 failed" in res.log[-1][2], res.log
    tree = _pilot_tree(env)
    assert tree["k8s/base/app.yaml"] == "image: v2\n", "the hand-edit beat the gated B"
    assert tree[GITOPS_PIN] == "pinned: digest-2\n", "Image Updater's pin was lost"
    assert _held(env, env.b)


def test_the_gitops_sync_never_moves_backwards_over_history_a_rebase_flattened(gitops_origin):
    """gitops/pilot may already hold copies of main commits made by the retry while it still
    rebased. The content check (`git cherry`) must refuse a re-run of B when C's change is held
    under another hash (miForge ab051f5a)."""
    env = gitops_origin
    _git(env.dev, "switch", "-q", "gitops/pilot")
    _git(env.dev, "-c", "user.name=t", "-c", "user.email=t@t", "cherry-pick", env.b, env.c)
    _git(env.dev, "push", "-q", "origin", "gitops/pilot")
    assert not _held(env, env.c), "precondition: C must be held only under another hash"
    before = _pilot_head(env)
    res = _run_gitops_sync(env, env.b, "b-rerun")
    assert not res.ok, f"an older gated commit converged over flattened history: {res.log}"
    assert res.log[-1][0] == "Never move gitops/pilot backwards", res.log[-1]
    assert "another hash" in res.log[-1][2] and env.c in res.log[-1][2], res.log[-1]
    assert _pilot_head(env) == before, "gitops/pilot moved"
    assert _pilot_tree(env)["k8s/base/app.yaml"] == "image: v3\n"
    # C itself is accepted, and afterwards C is held by hash.
    assert _run_gitops_sync(env, env.c, "c").ok
    assert _held(env, env.c)


def test_the_gitops_sync_never_moves_backwards_after_a_race_over_drift(gitops_origin):
    """miForge's F-2 review (ab051f5a, 2026-11-28). A race-flattened copy of a main commit is held
    under a new hash AND a new patch when the commit changes a file gitops/pilot had drifted on:
    a rebase replays D's `info -> warn` onto the hand-edited `debug`, `-X theirs` resolves it, and
    the copy's diff is `debug -> warn`. Neither the hash check nor `git cherry` (patch identity)
    can see such a copy, and a re-run of the older C's run converged `LOG_LEVEL` from D's `warn`
    back to `info`. The retry now merges, so D is held by hash and the re-run is refused."""
    env = gitops_origin
    _git(env.dev, "switch", "-q", "main")
    d = _commit(env.dev, "D", {"k8s/base/config.yaml": "LOG_LEVEL: warn\n"})
    _git(env.dev, "push", "-q", "origin", "main")
    res = _run_gitops_sync(env, d, "d", before_push=_image_updater_wins(env, "digest-2"))
    assert res.ok, res.log
    assert "attempt 1 failed" in res.log[-1][2], "precondition: the race did not happen"
    assert _pilot_tree(env)["k8s/base/config.yaml"] == "LOG_LEVEL: warn\n"
    before = _pilot_head(env)
    res = _run_gitops_sync(env, env.c, "c-rerun")
    assert not res.ok, f"an older gated commit converged after a race over drift: {res.log}"
    assert res.log[-1][0] == "Never move gitops/pilot backwards", res.log[-1]
    assert d in res.log[-1][2], res.log[-1]
    assert _pilot_head(env) == before, "gitops/pilot moved"
    tree = _pilot_tree(env)
    assert tree["k8s/base/config.yaml"] == "LOG_LEVEL: warn\n", "D's config was undone"
    assert tree[GITOPS_PIN] == "pinned: digest-2\n"
    # The newest commit is still accepted.
    assert _run_gitops_sync(env, d, "d-again").ok


# ── the gate script, run with the gitops gate's own environment ─────────────────────


class _Verdicts:
    """A fake GitHub API answering one completed push run per workflow, by conclusion."""

    def __init__(self, sha: str, conclusions: dict[str, str]):
        self.sha, self.conclusions = sha, conclusions

    def __call__(self, path: str):
        if "/jobs?" in path:
            run_id = int(path.split("/runs/")[1].split("/")[0])
            wf = sorted(self.conclusions)[run_id]
            return {"jobs": [{"name": "all shards", "conclusion": self.conclusions[wf]}]}
        wf = path.split("/workflows/")[1].split("/")[0]
        if "head_sha=" not in path or wf not in self.conclusions:
            return {"workflow_runs": []}
        i = sorted(self.conclusions).index(wf)
        return {"workflow_runs": [_run(i, self.sha, conclusion=self.conclusions[wf])]}


def _gitops_gate_main(monkeypatch, tmp_path, conclusions: dict[str, str]):
    """Run the gate script's main() with the gitops gate job's REAL env, against the real
    workflow files, answering each required workflow's run with the given conclusion."""
    mod = _gate_module()
    gate = _load(GITOPS)["jobs"][_gitops_gate_name()]
    sha = "f" * 40
    real = mod.Gate
    api = _Verdicts(sha, conclusions)
    monkeypatch.setattr(
        mod,
        "Gate",
        lambda repo, s, root: real(
            repo, s, root, get=api, sleep=lambda _: None, clock=iter(range(0, 10**6, 60)).__next__
        ),
    )
    out = tmp_path / "gate-out"
    out.write_text("")
    monkeypatch.chdir(REPO_ROOT)
    monkeypatch.setenv("GITHUB_REPOSITORY", PRIVATE)
    monkeypatch.setenv("SHA", sha)
    monkeypatch.setenv("REQUIRED_WORKFLOWS", gate["env"]["REQUIRED_WORKFLOWS"])
    monkeypatch.setenv("GITHUB_OUTPUT", str(out))
    return mod.main(), out.read_text(), sha


def test_the_gitops_gate_passes_the_commit_when_every_required_workflow_passed(
    monkeypatch, tmp_path
):
    required = _required(_load(GITOPS)["jobs"][_gitops_gate_name()])
    code, output, sha = _gitops_gate_main(monkeypatch, tmp_path, dict.fromkeys(required, "success"))
    assert code == 0 and output == f"sha={sha}\n", output


@pytest.mark.parametrize("red", ["backend-tests.yml", "frontend-ci.yml", "manual-ci.yml"])
def test_a_red_required_check_gives_the_gitops_sync_no_commit(monkeypatch, tmp_path, red):
    """One required workflow red for the pushed commit: the gate exits 1 and names no commit,
    and `sync` (which needs the gate) never starts. The list comes from the gate's own env."""
    required = _required(_load(GITOPS)["jobs"][_gitops_gate_name()])
    assert red in required, f"{red} is CI on main here, so the gitops gate must require it"
    conclusions = dict.fromkeys(required, "success")
    conclusions[red] = "failure"
    code, output, _ = _gitops_gate_main(monkeypatch, tmp_path, conclusions)
    assert code == 1 and "sha=" not in output, output


def test_the_converge_leaves_the_pin_to_the_pinner_even_if_main_carries_a_copy(tmp_path):
    """main must never track the pin file, but if a commit ever does, the converge must still not
    overwrite Image Updater's newer pin with main's stale one (the `:(exclude)` pathspec)."""
    origin = tmp_path / "origin.git"
    _git(tmp_path, "init", "-q", "--bare", "-b", "main", str(origin))
    dev = tmp_path / "dev"
    _git(tmp_path, "clone", "-q", str(origin), str(dev))
    _git(dev, "checkout", "-q", "-b", "main")
    a = _commit(dev, "A", {"k8s/base/app.yaml": "image: v1\n", GITOPS_PIN: "pinned: stale\n"})
    _git(dev, "checkout", "-q", "-b", "gitops/pilot")
    _commit(dev, "pin", {GITOPS_PIN: "pinned: digest-1\n"})
    _git(dev, "checkout", "-q", "main")
    b = _commit(dev, "B", {"k8s/base/app.yaml": "image: v2\n"})
    _git(dev, "push", "-q", "origin", "main", "gitops/pilot")
    env = SimpleNamespace(origin=origin, tmp=tmp_path, a=a, b=b)
    res = _run_gitops_sync(env, b, "b")
    assert res.ok, res.log
    tree = _pilot_tree(env)
    assert tree["k8s/base/app.yaml"] == "image: v2\n"
    assert tree[GITOPS_PIN] == "pinned: digest-1\n", "main's stale pin overwrote Image Updater's"


def test_no_pipefail_step_of_any_workflow_cuts_a_pipe_early():
    """miServer's train S-2 review (97c80def, 2026-11-28): under `set -o pipefail`, a reader that
    closes the pipe early (`head`, `grep -q`) can kill the writer with SIGPIPE, and the step then
    fails on a FOUND result (suite memory `pipefail-grep-q-refuses-found`; the gitops backwards
    check reads first lines with `sed -n 1p` for this). The end-to-end tests above hold a few
    commits, far below a pipe buffer, so they cannot tell the two apart; this reads the parsed
    steps of every workflow (miServer's reads the two syncs; the mirror's image build here moves
    what the cluster runs too)."""
    early = re.compile(r"\|\s*(?:head\b|grep\s+(?:-\w*q\w*|--quiet)\b)")
    checked: list[tuple[str, str]] = []
    for path in sorted(WORKFLOWS.glob("*.yml")):
        doc = _load(path.name)
        for job in (doc.get("jobs") or {}).values():
            for step in job.get("steps", []):
                run = step.get("run") or ""
                if "pipefail" not in run:
                    continue
                checked.append((path.name, str(step.get("name"))))
                assert not early.search(run), (path.name, step.get("name"))
    assert (GITOPS, "Never move gitops/pilot backwards") in checked, checked
    assert ("sync-to-clean.yml", "Never move the mirror backwards") in checked, checked
