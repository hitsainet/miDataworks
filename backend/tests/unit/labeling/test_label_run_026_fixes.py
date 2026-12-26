"""Three defects found live in 026 task 19.0 (J-Lens label-agreement judging, 2026-12-25).

1. The built-in J-Lens rubrics parse with ``verdict_line_v1`` (last line ``VERDICT: <value>``) but
   asked for "exactly one word" on the last line, so every answer that obeyed the prompt was a
   parse failure (45/45 on lr_fd55b318…). The judge's seed also recorded the whole
   ``X-miLLM-Seed`` header (``0;scope="request"``), parameters included.
2. Annotation sets keyed rows on ``existing_label`` alone: 20 features sharing one label became one
   row key, so one verdict landed on all of them.
3. A label run refused ``FIELD_MAP_INCOMPLETE`` for input fields the version holds under the very
   same column names.
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from src.clients.labelers.rubric_parsers import ParseFailure, verdict_line_v1
from src.core.errors import AppError
from src.schemas.labeling import RubricBody
from src.services import label_inputs, labeling_rules
from src.services.jlens import annotation
from src.services.jlens.contracts import ANNOTATION_KEY_COLUMNS
from src.services.row_keys import compute_row_key

SEED_DIR = Path(__file__).resolve().parents[3] / "src" / "seed"

# The stored answer of row 00e68da8… in lr_fd55b318cb876dabd439de1c, verbatim.
LIVE_ANSWER = (
    'The label "feature_00018" does not provide any clear indication of what the tokens mean. '
    "However, the tokens themselves suggest a theme of making something better or fixing errors. "
    "\n\nSince the tokens are more informative about their meaning than the label, I would say:"
    "\n\nreadout_uninformative"
)


def _seed_rubrics() -> list[tuple[Path, RubricBody]]:
    found = []
    for path in sorted(SEED_DIR.rglob("*.json")):
        doc = json.loads(path.read_text(encoding="utf-8"))
        body = doc.get("body") if isinstance(doc, dict) else None
        if isinstance(body, dict) and "parser" in body and "allowed_verdicts" in body:
            found.append((path, RubricBody.model_validate(body)))
    return found


class TestBuiltinRubricsAskForTheirParsersForm:
    def test_the_jlens_rubrics_are_found(self) -> None:
        names = {p.name for p, _ in _seed_rubrics()}
        assert {"jlens_label_agreement_v1.json", "jlens_readout_class_v1.json"} <= names

    @pytest.mark.parametrize("path,body", _seed_rubrics(), ids=lambda v: getattr(v, "name", ""))
    def test_verdict_line_rubrics_ask_for_the_verdict_line(
        self, path: Path, body: RubricBody
    ) -> None:
        if body.parser != "verdict_line_v1":
            pytest.skip("not a verdict-line rubric")
        prompt = "\n".join(m.content for m in body.messages)
        assert "VERDICT: <" in prompt, f"{path.name} never asks for the 'VERDICT: <value>' line"
        assert "exactly one word" not in prompt
        for verdict in body.allowed_verdicts:  # an answer obeying the prompt parses
            assert (
                verdict_line_v1(f"why\nVERDICT: {verdict}", body.allowed_verdicts).verdict
                == verdict
            )

    def test_the_live_answer_to_the_old_prompt_stays_a_parse_failure(self) -> None:
        # the parser is not loosened: the old run must be judged again with the new rubric version
        with pytest.raises(ParseFailure):
            verdict_line_v1(
                LIVE_ANSWER, ["agrees", "disagrees", "readout_uninformative", "insufficient"]
            )


class TestRecordedSeed:
    def test_seed_zero_is_confirmed(self) -> None:
        assert labeling_rules.recorded_seed(0) == 0

    def test_absent_is_not_confirmed(self) -> None:
        assert labeling_rules.recorded_seed(None) == labeling_rules.SEED_NOT_CONFIRMED


@pytest.fixture(autouse=False)
def data_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    from src.core.config import get_settings

    monkeypatch.setattr(get_settings(), "data_dir", tmp_path)  # duckdb reads only the data volume
    return tmp_path


def _version(tmp_path: Path) -> list[Path]:
    path = tmp_path / "features.parquet"
    pq.write_table(
        pa.table(
            {
                "existing_label": ["feature_00018"],
                "top_tokens": ['[" fix"]'],
                "feature_id": [18],
                "_dw_row_key": ["k" * 64],
            }
        ),
        path,
    )
    return [path]


@pytest.mark.usefixtures("data_dir")
class TestSameNameColumnsAutoMap:
    def test_unmapped_fields_read_the_same_named_column(self, tmp_path: Path) -> None:
        files = _version(tmp_path)
        assert label_inputs.check_field_map(files, {}, ["existing_label", "top_tokens"]) == {
            "existing_label": "existing_label",
            "top_tokens": "top_tokens",
        }

    def test_an_explicit_mapping_is_kept(self, tmp_path: Path) -> None:
        files = _version(tmp_path)
        got = label_inputs.check_field_map(
            files, {"existing_label": "top_tokens"}, ["existing_label", "top_tokens"]
        )
        assert got == {"existing_label": "top_tokens", "top_tokens": "top_tokens"}

    def test_a_field_with_no_such_column_is_still_refused(self, tmp_path: Path) -> None:
        with pytest.raises(AppError) as exc:
            label_inputs.check_field_map(_version(tmp_path), {}, ["text"])
        assert exc.value.code == "FIELD_MAP_INCOMPLETE"


class TestAnnotationRowKeyNamesTheFeature:
    def test_two_features_sharing_a_label_get_two_keys(self) -> None:
        a = {"sae_id": "s", "feature_id": 1, "existing_label": "", "top_tokens": "x"}
        b = {**a, "feature_id": 2}
        assert compute_row_key(a, ANNOTATION_KEY_COLUMNS) != compute_row_key(
            b, ANNOTATION_KEY_COLUMNS
        )

    def test_the_build_marks_the_identity_columns_as_content(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from src.services import version_build_service
        from src.services.jlens import fit_corpus

        sent: list[Any] = []

        async def fake_instantiate(*_a: Any, **_k: Any) -> tuple[str, str]:
            return "rcp", "rev"

        async def fake_request_build(_db: Any, req: Any, *_a: Any) -> Any:
            sent.append(req)
            return SimpleNamespace(kind="queued", job_id="job", version_id="ver")

        monkeypatch.setattr(fit_corpus, "instantiate", fake_instantiate)
        monkeypatch.setattr(version_build_service, "request_build", fake_request_build)
        asyncio.run(annotation._build(None, None, None, "ds", "src", {}, "name", "description"))
        assert len(sent) == 1
        roles = dict(sent[0].column_roles)
        assert roles == dict.fromkeys(ANNOTATION_KEY_COLUMNS, "content")
        assert {"sae_id", "feature_id"} <= set(roles)


# --- the callers (suite memory mutation-survivors-cluster-on-callers) ----------------------------

SRC = Path(__file__).resolve().parents[3] / "src"


def _completed_map_assignments(relative: str) -> dict[str, int]:
    """Per enclosing function: ``<x>.field_map = await run_in_threadpool(<...>.check_field_map,
    ...)``, i.e. the completed map REPLACES the request's, so the plan, the identity and the stored
    run all read it. A bare call that drops the answer is not counted."""
    import ast

    tree = ast.parse((SRC / relative).read_text(encoding="utf-8"))
    found: dict[str, int] = {}
    for fn in ast.walk(tree):
        if not isinstance(fn, ast.AsyncFunctionDef | ast.FunctionDef):
            continue
        for node in ast.walk(fn):
            if not (isinstance(node, ast.Assign) and len(node.targets) == 1):
                continue
            target = node.targets[0]
            value = node.value.value if isinstance(node.value, ast.Await) else node.value
            if (
                isinstance(target, ast.Attribute)
                and target.attr == "field_map"
                and isinstance(value, ast.Call)
                and any(
                    isinstance(a, ast.Attribute) and a.attr == "check_field_map" for a in value.args
                )
            ):
                found[fn.name] = found.get(fn.name, 0) + 1
    return found


def test_the_judge_and_classifier_plan_keeps_the_completed_map() -> None:
    assert _completed_map_assignments("services/label_run_service.py") == {"_plan_by_role": 1}


def test_the_sample_and_keep_share_routes_keep_the_completed_map() -> None:
    assert sum(_completed_map_assignments("api/v1/endpoints/labeling.py").values()) == 2


def test_the_engine_records_the_seed_through_recorded_seed() -> None:
    from tests.support.ast_calls import calls

    found = calls("services.labeling_rules.recorded_seed")
    assert {k: len(v) for k, v in found.items()} == {
        ("services/label_run_engine.py", "_judge_one"): 1
    }
