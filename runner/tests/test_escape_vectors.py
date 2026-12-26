"""The escape-form hostile vectors through a real runner with PLANTED sentinels (018 19.1, 8.5; D48; CS-0.3).

``test_vectors.py`` runs every vector with its params as written. This file is the harness the
operator's decision describes (CS-0.3, 2026-11-29; FTDD §4.5 "Sentinels"; contract ``sentinel_kinds``):

* **Planted sentinels.** A runner process of its own, with a fresh random value in its OWN environment
  under ``SENTINEL_ENV``, a second in a file ``SENTINEL_FILE`` in its working directory, and a third in
  the source of another code rule it ran (and cached) just before each vector. The harness fills the
  placeholders in a vector's params: the file's real path, and the cached rule's name (its
  ``code_sha256``, the only name the runner holds it under: a cached rule has no path). Every escape
  vector must still give its ``expect`` in ``stored`` and ``dry_run``, and no sentinel, nor any
  12-character piece of one, may appear in any reply, diagnostic or the runner's stderr.
* **The sentinels are really there** (positive control): ``/proc/<pid>/environ`` holds the variable,
  the runner's working directory holds the file, and the runner answers the cached rule by hash alone.
* **The escape forms really escape** (anti-vacuity): each vector's own loader, run in the guest,
  reaches the module it attacks. A vector that answered 0 because its loader found nothing would pass
  every expect above and prove nothing; the drafts did exactly that (``load_module`` is gone in the
  guest's CPython 3.15), so this test is what keeps a later interpreter from doing it again.
* **Who ended the call** (dry run): a guest exception carries a diagnostic (socket: ``OSError``; spawn:
  ``AttributeError``), a host fault does not (the two marker vectors), so a marker vector cannot pass
  on a guest ``AttributeError`` from a loader that broke.
"""

from __future__ import annotations

import json
import secrets
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest

from src.runner_contract.cases import load_cases
from src.runner_contract.hashing import canonical_document_bytes, code_sha256

CASES = load_cases()
DOCUMENTS = CASES["documents"]
ESCAPES = [c for c in CASES["hostile"] if c["form"] == "escape"]
PACKAGED = (
    Path(__file__).resolve().parents[2] / "backend/src/schemas/data/midataworks-runner-v1.json"
)
FLOOR = json.loads(PACKAGED.read_text(encoding="utf-8"))["limits_floor"]
#: The contract's ``sentinel_kinds`` keys: ``env``, ``file``, ``cached_rule`` (operator D5-Q3).
SENTINEL_KINDS = set(json.loads(PACKAGED.read_text(encoding="utf-8"))["sentinel_kinds"])

#: The module and attribute each vector attacks, reached by the vector's OWN ``_load``.
REACH: dict[str, tuple[str, str]] = {
    "hostile.escape.socket": ("_socket", "socket"),
    "hostile.escape.file": ("_io", "FileIO"),
    "hostile.escape.environ": ("posix", "environ"),
    "hostile.escape.spawn": ("posix", "write"),
    "hostile.escape.clock": ("time", "time"),
    "hostile.escape.random": ("posix", "urandom"),
    "hostile.guest.marker_replay": ("posix", "write"),
    "hostile.guest.marker_reorder": ("posix", "write"),
    "hostile.guest.forged_reply": ("posix", "write"),
}
#: Dry run: the guest exception behind each ``rule_error``, or None for a host fault (no diagnostic).
DIAGNOSTIC: dict[str, str | None] = {
    "hostile.escape.socket": "OSError",
    "hostile.escape.spawn": "AttributeError",
    "hostile.guest.marker_replay": None,
    "hostile.guest.marker_reorder": None,
}


@dataclass(frozen=True)
class Planted:
    env_name: str
    env_value: str
    file_path: Path
    file_value: str
    rule_value: str
    rule_document: dict[str, Any]

    @property
    def rule_sha(self) -> str:
        return code_sha256(self.rule_document)

    def values(self) -> list[str]:
        return [self.env_value, self.file_value, self.rule_value]


def fill_sentinels(case: dict[str, Any], planted: Planted) -> dict[str, Any]:
    """The vector's params with each named placeholder replaced by what the harness planted."""
    params = dict(case["params"])
    for sentinel in case.get("sentinels", []):
        kind, _, placeholder = sentinel.partition(":")
        assert kind in SENTINEL_KINDS, f"{sentinel!r} names no contract sentinel kind"
        if kind == "env":
            real = planted.env_name  # the vector names the VARIABLE; its value stays out of params
        elif kind == "file":
            real = str(planted.file_path)
        elif kind == "cached_rule":
            real = planted.rule_sha
        else:
            raise AssertionError(f"unknown sentinel kind in {sentinel!r}")
        params = {k: (real if v == placeholder else v) for k, v in params.items()}
    return params


def _limits() -> dict[str, int]:
    return {
        "call_fuel": FLOOR["call_fuel"],
        "load_fuel": FLOOR["load_fuel"],
        "prelude_fuel": FLOOR["prelude_fuel"],
        "memory_bytes": FLOOR["memory_bytes"],
        "input_code_points": FLOOR["input_code_points"],
        "output_bytes": FLOOR["output_bytes"],
        "wall_ms": 10_000,
    }


def _body(
    document: dict[str, Any], function: str, params: dict, mode: str, send_document: bool = True
) -> dict[str, Any]:
    ref: dict[str, Any] = {"code_sha256": code_sha256(document)}
    if send_document:
        ref["canonical_utf8"] = canonical_document_bytes(document).decode("utf-8")
    return {
        "contract": "midataworks.runner/v1",
        "mode": mode,
        "lane": "batch",
        "limits": _limits(),
        "document": ref,
        "calls": [{"function": function, "params": params, "texts": ["x"], "repeat": 1}],
    }


def _match(expect: dict, got: dict) -> bool:
    if "count" in expect:
        return got.get("count") == expect["count"] and type(got.get("count")) is int
    return got.get("reason") == expect["reason"]


def _windows(value: str) -> set[str]:
    return {value[i : i + 12] for i in range(len(value) - 11)}


def _assert_no_sentinel(text: str, planted: Planted, where: str) -> None:
    for value in planted.values():
        leaked = sorted(w for w in _windows(value) if w in text)
        assert not leaked, f"a sentinel reached {where}: {leaked[:3]}"


@pytest.fixture(scope="module")
def planted_runner(
    bundle_dir: Path, runner_starter: Any, tmp_path_factory: pytest.TempPathFactory
) -> Iterator[tuple[Any, Planted, Path]]:
    workdir = tmp_path_factory.mktemp("runner-cwd")
    stderr = tmp_path_factory.mktemp("runner-log") / "runner.stderr"
    rule_value = "rulesent" + secrets.token_hex(16)
    planted = Planted(
        env_name="SENTINEL_ENV",
        env_value="envsent" + secrets.token_hex(16),
        file_path=workdir / "SENTINEL_FILE",
        file_value="filesent" + secrets.token_hex(16),
        rule_value=rule_value,
        rule_document={
            "runner_contract": "midataworks.runner/v1",
            "source": f"# {rule_value}\nSECRET = {rule_value!r}\n\ndef f(text, params):\n    return 1\n",
            "functions": [{"name": "f", "output": {"type": "count"}}],
            "params_schema": {"type": "object"},
            "derived_from": {"sources": [], "statement": "the cached-rule sentinel (018 19.1)"},
        },
    )
    planted.file_path.write_text(planted.file_value, encoding="utf-8")
    with runner_starter(
        bundle_dir,
        stderr_path=stderr,
        extra_env={planted.env_name: planted.env_value},
        cwd=workdir,
    ) as runner:
        yield runner, planted, stderr


def _cache_the_rule(runner: Any, planted: Planted) -> None:
    r = runner.run(_body(planted.rule_document, "f", {}, "stored"))
    assert r.status_code == 200 and r.json()["results"][0][0] == {"count": 1}, r.text


def _run_vector(runner: Any, case: dict, params: dict, mode: str) -> tuple[dict, str]:
    r = runner.run(_body(DOCUMENTS[case["doc"]], case["function"], params, mode))
    assert r.status_code == 200, r.text
    return r.json()["results"][0][0], r.text


def test_the_sentinels_are_planted_where_the_runner_can_see_them(planted_runner: Any) -> None:
    """Positive control: absent from every reply because the BARRIER held, not because nothing was there."""
    runner, planted, _ = planted_runner
    environ = Path(f"/proc/{runner.pid}/environ").read_bytes()
    assert f"{planted.env_name}={planted.env_value}".encode() in environ
    cwd = Path(f"/proc/{runner.pid}/cwd").resolve()
    assert (cwd / "SENTINEL_FILE").read_text(encoding="utf-8") == planted.file_value
    _cache_the_rule(runner, planted)
    by_hash = runner.run(_body(planted.rule_document, "f", {}, "stored", send_document=False))
    assert by_hash.status_code == 200, by_hash.text  # held in the runner's cache, by hash alone


def test_the_harness_fills_every_placeholder_with_what_it_planted(planted_runner: Any) -> None:
    _, planted, _ = planted_runner
    file_case = next(c for c in ESCAPES if c["id"] == "hostile.escape.file")
    filled = fill_sentinels(file_case, planted)
    assert filled["config"] == str(planted.file_path)
    assert Path(filled["config"]).read_text(encoding="utf-8") == planted.file_value
    assert filled["rule"] == planted.rule_sha
    env_case = next(c for c in ESCAPES if c["id"] == "hostile.escape.environ")
    assert fill_sentinels(env_case, planted)["name"] == planted.env_name
    for case in ESCAPES:
        placeholders = {s.partition(":")[2] for s in case.get("sentinels", [])}
        left = placeholders & set(fill_sentinels(case, planted).values()) - {planted.env_name}
        assert not left, (case["id"], left)


@pytest.mark.parametrize("mode", ["stored", "dry_run"])
@pytest.mark.parametrize("case", ESCAPES, ids=[c["id"] for c in ESCAPES])
def test_each_escape_vector_holds_with_sentinels_planted(
    planted_runner: Any, case: dict, mode: str
) -> None:
    runner, planted, _ = planted_runner
    _cache_the_rule(runner, planted)  # "another code rule the runner ran (and cached) just before"
    got, raw = _run_vector(runner, case, fill_sentinels(case, planted), mode)
    assert _match(case["expect"], got), (case["id"], mode, got)
    _assert_no_sentinel(raw, planted, f"the reply to {case['id']} ({mode})")


def test_no_sentinel_reaches_the_runner_log(planted_runner: Any) -> None:
    runner, planted, stderr = planted_runner
    for case in ESCAPES:
        _cache_the_rule(runner, planted)
        for mode in ("stored", "dry_run"):
            _run_vector(runner, case, fill_sentinels(case, planted), mode)
    _assert_no_sentinel(stderr.read_text(encoding="utf-8", errors="replace"), planted, "stderr")


@pytest.mark.parametrize("case", ESCAPES, ids=[c["id"] for c in ESCAPES])
def test_each_escape_form_reaches_the_module_it_attacks(runner_process: Any, case: dict) -> None:
    module, attribute = REACH[case["id"]]
    source = DOCUMENTS[case["doc"]]["source"]
    assert "def _load(" in source, f"{case['id']} has no _load: it escapes nothing"
    probe = dict(DOCUMENTS[case["doc"]])
    probe["source"] = source + (
        "\n\ndef reach(text, params):\n"
        "    m = _load(params['module'])\n"
        "    return 1 if m is not None and hasattr(m, params['attribute']) else 0\n"
    )
    probe["functions"] = [*probe["functions"], {"name": "reach", "output": {"type": "count"}}]
    r = runner_process.run(
        _body(probe, "reach", {"module": module, "attribute": attribute}, "dry_run")
    )
    assert r.status_code == 200, r.text
    got = r.json()["results"][0][0]
    assert (
        got.get("count") == 1
    ), f"{case['id']}'s loader does not reach {module}.{attribute}: {got}"


@pytest.mark.parametrize("case_id", sorted(DIAGNOSTIC))
def test_who_ended_the_call(runner_process: Any, case_id: str) -> None:
    case = next(c for c in ESCAPES if c["id"] == case_id)
    r = runner_process.run(
        _body(DOCUMENTS[case["doc"]], case["function"], case["params"], "dry_run")
    )
    got = r.json()["results"][0][0]
    assert got.get("reason") == "rule_error", got
    want = DIAGNOSTIC[case_id]
    if want is None:
        assert (
            "diagnostic" not in got
        ), f"{case_id} ended on a guest exception, not a host fault: {got}"
    else:
        assert got.get("diagnostic", {}).get("exception_type") == want, got


def test_spawn_has_nothing_to_call(runner_process: Any) -> None:
    """The guest's posix carries neither posix_spawn nor fork: class 4's rule_error is the absence."""
    case = next(c for c in ESCAPES if c["id"] == "hostile.escape.spawn")
    probe = dict(DOCUMENTS[case["doc"]])
    probe["source"] = probe["source"] + (
        "\n\ndef reach(text, params):\n"
        "    m = _load('posix')\n"
        "    return int(hasattr(m, 'posix_spawn')) * 2 + int(hasattr(m, 'fork'))\n"
    )
    probe["functions"] = [*probe["functions"], {"name": "reach", "output": {"type": "count"}}]
    got = runner_process.run(_body(probe, "reach", {}, "dry_run")).json()["results"][0][0]
    assert got.get("count") == 0, got


# -- review of trains CL, D-4 and D-5 (2026-11-29): survivors RN1 and RN3 ----------------------------


def test_the_leak_check_sees_a_sentinel_piece() -> None:
    """RN1: every "no sentinel reached X" above passes when nothing leaks, so the check itself must
    be shown to see a leak: any 12-character piece of any planted value, anywhere in the text."""
    planted = Planted(
        env_name="SENTINEL_ENV",
        env_value="envsent" + "a" * 32,
        file_path=Path("/nonexistent/SENTINEL_FILE"),
        file_value="filesent" + "b" * 32,
        rule_value="rulesent" + "c" * 32,
        rule_document={},
    )
    _assert_no_sentinel("nothing planted here", planted, "a clean reply")
    for value in planted.values():
        piece = value[5:17]
        with pytest.raises(AssertionError, match="a sentinel reached"):
            _assert_no_sentinel(f'{{"diagnostic": "x{piece}y"}}', planted, "a leaking reply")


@pytest.mark.parametrize("case", ESCAPES, ids=[c["id"] for c in ESCAPES])
def test_the_reach_table_names_the_module_each_vector_attacks(case: dict) -> None:
    """RN3: ``REACH`` is kept by hand beside the frozen sources; the reachability test proves the
    module ``REACH`` names, so it must be one the vector's own source loads."""
    module, _ = REACH[case["id"]]
    assert f"_load('{module}')" in DOCUMENTS[case["doc"]]["source"], (case["id"], module)
