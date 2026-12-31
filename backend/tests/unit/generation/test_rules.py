"""The pure guards, identities and seeds (007 FTASKS 3.1 – 3.4, 3.8)."""

from __future__ import annotations

import subprocess
import sys

import pytest

from src.services.generation import rules

# --- seeds (3.1, 3.2) ------------------------------------------------------------------------

KEYS = [f"{i:064x}" for i in range(200)]


def test_seeded_selection_is_deterministic_and_differs_across_seeds() -> None:
    a = rules.select_seeds(KEYS, 20, 7)
    assert a == rules.select_seeds(list(reversed(KEYS)), 20, 7), "depends on the set, not order"
    assert a != rules.select_seeds(KEYS, 20, 8)
    assert len(set(a)) == 20 and set(a) <= set(KEYS)


def test_selection_never_exceeds_the_pool() -> None:
    assert sorted(rules.select_seeds(KEYS[:3], 10, 1)) == sorted(KEYS[:3])
    assert rules.select_seeds([], 10, 1) == []


@pytest.mark.parametrize(
    ("origin", "split", "ok"),
    [
        ("source", "train", True),
        ("generated", "train", False),
        ("source", "test", False),
        (None, "train", False),
    ],
)
def test_the_per_row_recheck_admits_only_source_rows_of_seed_splits(
    origin: str | None, split: str, ok: bool
) -> None:
    assert rules.row_is_eligible_seed(origin, split, ["train"]) is ok


def test_response_seed_is_the_same_in_another_process() -> None:
    here = rules.response_seed(42, "k" * 64, 3)
    code = (
        "import os;os.environ.setdefault('X','1');"
        "from src.services.generation import rules;"
        "print(rules.response_seed(42, 'k'*64, 3))"
    )
    out = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, check=True
    ).stdout.strip()
    assert int(out) == here
    assert 0 <= here < 2**31
    assert rules.response_seed(42, "k" * 64, 4) != here


def test_record_index_orders_seed_then_response_then_side() -> None:
    assert rules.record_index(0, 0, 3) == 0
    assert rules.record_index(1, 2, 3) == 5
    assert rules.record_index(1, 0, 1, "a") == 2 and rules.record_index(1, 0, 1, "b") == 3


# --- body overrides --------------------------------------------------------------------------


def test_body_overrides() -> None:
    kw = {"sae_id": "s", "features": [(1, 2.0)], "profile_name": "p"}
    assert rules.body_overrides("profile", steering_supported=True, is_millm=True, **kw) == {
        "profile": "p"
    }
    assert rules.body_overrides("inline", steering_supported=True, is_millm=True, **kw) == {
        "steering": {"features": [{"index": 1, "strength": 2.0}], "sae_id": "s"}
    }
    assert rules.body_overrides("none", steering_supported=True, is_millm=True, **kw) == {
        "steering": {"features": []}
    }
    assert rules.body_overrides("none", steering_supported=False, is_millm=True, **kw) == {}
    assert rules.body_overrides("profile", steering_supported=True, is_millm=False, **kw) == {}


def test_body_overrides_on_a_gguf_model_send_no_steering_field() -> None:
    """2026-11-16: miServer's llama.cpp engine refuses every steering field, the explicit empty set
    included (``request_policy.py`` ``_STEER_LC``), so an unsteered GGUF side sends none at all;
    a steered side on GGUF is a refusal, never a silently dropped field."""
    kw = {"sae_id": "s", "features": [(1, 2.0)], "profile_name": "p"}
    assert (
        rules.body_overrides("none", steering_supported=True, is_millm=True, gguf=True, **kw) == {}
    )
    # the transformers default is unchanged: the explicit empty set (FR-007.21)
    assert rules.body_overrides(
        "none", steering_supported=True, is_millm=True, gguf=False, **kw
    ) == {"steering": {"features": []}}
    for kind in ("inline", "profile"):
        with pytest.raises(rules.GenerationRuleError) as exc:
            rules.body_overrides(kind, steering_supported=True, is_millm=True, gguf=True, **kw)
        assert exc.value.code == "STEERING_UNSUPPORTED"


# --- one axis (3.3, 3.4) -----------------------------------------------------------------------


def inline(
    features: dict[int, float], sae: str = "s", model: str = "m", layer: int = 3
) -> rules.EffectiveSet:
    return rules.EffectiveSet("inline", model_id=model, sae_id=sae, layer=layer, features=features)


def test_identical_sets_are_not_one_axis() -> None:
    with pytest.raises(rules.NotOneAxis) as exc:
        rules.one_axis_or_raise(inline({1: 2.0}), inline({1: 2.0}))
    assert exc.value.code == "NOT_ONE_AXIS" and exc.value.details["differing"] == []


def test_one_index_is_one_axis() -> None:
    assert rules.one_axis_or_raise(inline({1: 2.0, 5: 1.0}), inline({1: 2.0, 5: 3.0})) == 5


def test_two_indices_list_both() -> None:
    with pytest.raises(rules.NotOneAxis) as exc:
        rules.one_axis_or_raise(inline({1: 2.0, 5: 1.0}), inline({1: 3.0, 5: 3.0}))
    assert [d["index"] for d in exc.value.details["differing"]] == [1, 5]


def test_an_absent_index_counts_as_zero() -> None:
    assert rules.one_axis_or_raise(inline({}), inline({7: 6.0})) == 7
    with pytest.raises(rules.NotOneAxis):
        rules.one_axis_or_raise(inline({7: 0.0}), inline({}))


@pytest.mark.parametrize(
    "other",
    [inline({1: 3.0}, sae="t"), inline({1: 3.0}, model="n"), inline({1: 3.0}, layer=4)],
    ids=["sae", "model", "layer"],
)
def test_a_different_sae_model_or_layer_is_refused(other: rules.EffectiveSet) -> None:
    with pytest.raises(rules.NotOneAxis) as exc:
        rules.one_axis_or_raise(inline({1: 2.0}), other)
    assert exc.value.details["not_comparable"]


def test_one_cluster_profile_at_two_intensities_lists_every_member() -> None:
    """P-22: a cluster dial moves every member, so it is never one axis."""
    profile = {
        "id": "p1",
        "name": "humor",
        "model_id": "m",
        "sae_id": "s",
        "layer": 3,
        "steering": {"10": 2.0, "20": -1.0, "30": 4.0},
        "updated_at": "2026-10-07T00:00:00Z",
    }
    a = rules.resolve_effective_set(
        {"kind": "profile", "profile_name": "humor"}, {**profile, "intensity": 1.0}
    )
    b = rules.resolve_effective_set(
        {"kind": "profile", "profile_name": "humor"}, {**profile, "intensity": 2.0}
    )
    with pytest.raises(rules.NotOneAxis) as exc:
        rules.one_axis_or_raise(a, b)
    assert [d["index"] for d in exc.value.details["differing"]] == [10, 20, 30]


def test_profile_effective_values_are_stored_values_times_lambda() -> None:
    profile = {
        "id": "p",
        "name": "n",
        "steering": {"4": 3.0, "9": 0.0},
        "intensity": 0.5,
        "updated_at": "t",
    }
    effective = rules.resolve_effective_set({"kind": "profile", "profile_name": "n"}, profile)
    assert dict(effective.features) == {4: 1.5}


# --- identities and judge independence (3.8) ---------------------------------------------------


def test_identity_reports_missing_revision_and_steering_honestly() -> None:
    ident = rules.generator_identity("m", None, None)
    assert ident.as_dict() == {"model_id": "m", "revision": "not reported", "set_hash": "none"}


# --- judge independence by model family (027 FR-027.6; ENH-018 F03) ----------------------------

LLAMA_8B = "meta-llama/Llama-3.1-8B-Instruct"
STEER = "sha256:" + "a" * 64


def test_family_key_ftid_examples() -> None:
    from src.services.generation import model_families as mf

    for model in (
        LLAMA_8B,
        "bartowski/Llama-3.1-8B-Instruct-GGUF",
        "meta-llama/Llama-3.1-70B-Instruct",
    ):
        assert mf.family_key(model) == "llama-3.1", model
    assert mf.family_key("Qwen/Qwen2.5-7B-Instruct") == "qwen2.5"
    assert mf.family_key("TheBloke/Mistral-7B-Instruct-v0.2-AWQ") != mf.family_key(
        "Qwen/Qwen2.5-7B"
    )
    assert mf.family_key("org/Model-8B-Q4_K_M") == "model"
    # TD-027-1: no module-level alias table (it would drift between API and worker processes);
    # the operator's table is passed in by every caller
    assert not hasattr(mf, "FAMILY_ALIASES")
    assert mf.family_key("org/Model-8B-Q4_K_M", {"model": "llama-3.1"}) == "llama-3.1"
    assert mf.family_key("org/Model-8B-Q4_K_M", {}) == "model"


def test_same_family_publisher_prefix() -> None:
    from src.services.generation import model_families as mf

    assert mf.same_family("meta-llama-3.1-8b", "llama-3.1-8b-it")
    assert not mf.same_family("Llama-3.1-8B-Instruct", "Qwen/Qwen2.5-7B-Instruct")
    assert not mf.same_family("gen-model-7b", "judge-model-9b")


def test_aliases_join_two_families_and_name_the_aliased_one() -> None:
    """TD-027-1: an alias applies to the stripped key, once (never chained), on both sides and on
    a distilled model's teacher and student; ``judge_family_conflicts`` names the family after
    the alias."""
    from src.services.generation import model_families as mf
    from src.services.generation import rules

    aliases = {"gen-model": "house", "judge-model": "house"}
    assert mf.same_family("gen-model-7b", "judge-model-9b", aliases)
    assert not mf.same_family("gen-model-7b", "judge-model-9b", {"gen-model": "house"})
    assert mf.family_key("x/house-7b", {"house": "llama-3.1", "llama-3.1": "qwen2.5"}) == (
        "llama-3.1"
    )
    assert mf.family_keys("deepseek-ai/DeepSeek-R1-Distill-Acme-7B", {"acme": "qwen"}) == {
        "deepseek-r1",
        "qwen",
    }
    judge = rules.generator_identity("judge-model-9b", None, None)
    generator = rules.generator_identity("gen-model-7b", "r1", None)
    assert rules.judge_family_conflicts(judge, [generator]) == []
    (conflict,) = rules.judge_family_conflicts(judge, [generator], aliases)
    assert conflict["family"] == "house"
    assert "house" in rules.conflict_error(judge, [conflict], inherited_from=None).message


# The six F03 cases: the shipped identity rule refused only the first.
F03_CASES = [
    ((LLAMA_8B, "r1", None), (LLAMA_8B, "r1", None)),
    ((LLAMA_8B, "r1", None), (LLAMA_8B, "r1", STEER)),
    ((LLAMA_8B, "r1", None), ("meta-llama/Llama-3.1-70B-Instruct", "r9", None)),
    (("meta-llama/llama-3.1-8b-instruct", None, None), (LLAMA_8B, None, None)),
    (("bartowski/Llama-3.1-8B-Instruct-GGUF", None, None), (LLAMA_8B, None, None)),
    (("m", "r1", None), ("m", "r2", None)),
]


@pytest.mark.parametrize(("judge", "generator"), F03_CASES)
def test_the_six_f03_cases_refuse(judge: tuple, generator: tuple) -> None:
    conflicts = rules.judge_family_conflicts(
        rules.generator_identity(*judge), [rules.generator_identity(*generator)]
    )
    assert len(conflicts) == 1 and set(conflicts[0]) == {"judge", "generator", "family"}


def test_a_different_family_does_not_conflict() -> None:
    judge = rules.generator_identity("meta-llama/Llama-3.1-8B", "r1", None)
    assert not rules.judge_family_conflicts(
        judge, [rules.generator_identity("Qwen/Qwen2.5-7B", "r1", None)]
    )


def test_steered_copy_conflicts() -> None:
    """M-9: steering does not make the same weights a different model (FR-027.6)."""
    judge = rules.generator_identity(LLAMA_8B, "r1", None)
    steered = rules.generator_identity(LLAMA_8B, "r1", STEER)
    (conflict,) = rules.judge_family_conflicts(judge, [steered])
    assert conflict["family"] == "llama-3.1"
    assert conflict["generator"]["set_hash"] == STEER


def test_two_not_reported_revisions_of_one_model_conflict() -> None:
    judge = rules.generator_identity("m", None, None)
    assert rules.judge_family_conflicts(judge, [rules.generator_identity("m", None, None)])


def test_one_not_reported_revision_still_conflicts() -> None:
    judge = rules.generator_identity("m", "r1", None)
    assert rules.judge_family_conflicts(judge, [rules.generator_identity("m", None, None)])


def test_two_reported_different_revisions_do_not_conflict() -> None:
    """Changed on purpose (027 FR-027.6): two revisions of one model are one family; they conflict.
    The name is kept so the F03 pin is visibly turned around."""
    judge = rules.generator_identity("m", "r1", None)
    assert rules.judge_family_conflicts(judge, [rules.generator_identity("m", "r2", None)])


def test_a_different_steering_set_is_a_different_generator() -> None:
    """Changed on purpose (027 FR-027.6): a steered copy is the same family; it conflicts."""
    judge = rules.generator_identity("m", "r1", None)
    steered = rules.generator_identity("m", "r1", STEER)
    assert rules.judge_family_conflicts(judge, [steered])


def test_the_endpoint_is_ignored() -> None:
    """The same model on two base URLs is the same model (T-35): identity has no URL at all."""
    judge = rules.generator_identity("m", "r1", None)
    assert rules.judge_family_conflicts(judge, [rules.generator_identity("m", "r1", None)])
    assert "base_url" not in judge.as_dict()


def test_conflict_error_names_the_inheritance() -> None:
    judge = rules.generator_identity("m", None, None)
    conflicts = rules.judge_family_conflicts(judge, [judge])
    error = rules.conflict_error(judge, conflicts, inherited_from="judge")
    assert error.code == "JUDGE_IS_GENERATOR" and "inherits the judge" in error.message
    assert error.details["conflicts"] == conflicts
    assert error.details["family"] == "m"


def test_conflict_error_names_the_family_and_never_offers_steering() -> None:
    judge = rules.generator_identity(LLAMA_8B, "r1", None)
    conflicts = rules.judge_family_conflicts(
        judge, [rules.generator_identity("meta-llama/Llama-3.1-70B-Instruct", "r1", STEER)]
    )
    for inherited in (None, "judge"):
        error = rules.conflict_error(judge, conflicts, inherited_from=inherited)
        assert "steer the generator" not in error.message
        assert "llama-3.1" in error.message and error.details["family"] == "llama-3.1"
    plain = rules.conflict_error(judge, conflicts, inherited_from=None)
    assert "Choose a judge from a different model family." in plain.message


def test_held_out_guard() -> None:
    splits = [{"name": "train", "held_out": False}, {"name": "test", "held_out": True}]
    assert rules.held_out_guard(splits, "v1") == ["test"]
    with pytest.raises(rules.HeldOutMissing) as exc:
        rules.held_out_guard([{"name": "train", "held_out": False}], None)
    assert exc.value.status == 409 and exc.value.details["next_step"]["operator"] == "split"
    # 007 mutation round (2026-10-17), survivor C3: a held-out split whose ORIGIN is unknown is no
    # held-out split (its test rows cannot be traced to where they were first held out)
    with pytest.raises(rules.HeldOutMissing):
        rules.held_out_guard(splits, None)


def test_seed_split_guard() -> None:
    rules.seed_split_guard(["train"], ["test"])
    with pytest.raises(rules.HeldOutSeed) as exc:
        rules.seed_split_guard(["train", "test"], ["test"])
    assert exc.value.details["held_out_seed_splits"] == ["test"]


def test_template_rendering_and_placeholders() -> None:
    assert rules.placeholders("Q: {prompt} ({topic}) {{literal}}") == ["prompt", "topic"]
    assert rules.render_template("Q: {prompt} {{x}}", {"prompt": "hi"}) == "Q: hi {x}"


# Review 027 F2: the common id forms of one model (Ollama tags, dated and "-latest" API names,
# "-vN" revisions, context and mixture-of-experts tokens, size words) give one family; another
# generation or another vendor's model stays a different family (FTID §6 keeps the version).
SAME_FAMILY_PAIRS = [
    ("Qwen/Qwen2.5-7B-Instruct", "qwen2.5:7b"),
    ("Qwen/Qwen2.5-7B-Instruct", "ollama/qwen2.5:7b-instruct-q4_K_M"),
    ("meta-llama/Llama-3.1-8B-Instruct", "llama3.1:8b"),
    ("google/gemma-2-9b-it", "gemma2:9b"),
    ("gpt-4o", "gpt-4o-2024-08-06"),
    ("claude-3-5-sonnet-20241022", "claude-3-5-sonnet-latest"),
    ("mistralai/Mistral-7B-Instruct-v0.3", "mistralai/Mistral-7B-Instruct-v0.2"),
    ("qwen3", "Qwen/Qwen3-30B-A3B"),
    ("phi-3", "microsoft/phi-3-mini-4k-instruct"),
]
DIFFERENT_FAMILY_PAIRS = [
    ("Qwen/Qwen2.5-7B-Instruct", "Qwen/Qwen3-8B"),
    ("qwen2.5:7b", "qwen3:8b"),
    ("meta-llama/Llama-3.1-8B-Instruct", "meta-llama/Llama-3.2-3B-Instruct"),
    ("google/gemma-2-9b-it", "Qwen/Qwen2.5-7B-Instruct"),
    ("gpt-4o", "gpt-4.1"),
    ("gemma2:9b", "gemma3:12b"),
]


@pytest.mark.parametrize("a,b", SAME_FAMILY_PAIRS)
def test_common_id_forms_are_one_family(a: str, b: str) -> None:
    from src.services.generation import model_families as mf

    assert mf.family_key(a) == mf.family_key(b), (mf.family_key(a), mf.family_key(b))
    assert mf.same_family(a, b)


@pytest.mark.parametrize("a,b", DIFFERENT_FAMILY_PAIRS)
def test_other_generations_and_vendors_stay_different(a: str, b: str) -> None:
    from src.services.generation import model_families as mf

    assert not mf.same_family(a, b), (mf.family_key(a), mf.family_key(b))


# Review 027 round 2 (F-A): Bedrock and OpenRouter ids, YYMM dates, and the decided non-merges.
SAME_FAMILY_PAIRS_R2 = [
    ("anthropic.claude-3-5-sonnet-20241022-v2:0", "claude-3-5-sonnet-latest"),
    ("us.anthropic.claude-3-5-sonnet-20241022-v2:0", "claude-3-5-sonnet-20241022"),
    ("meta.llama3-1-8b-instruct-v1:0", "meta-llama/Llama-3.1-8B-Instruct"),
    ("anthropic/claude-3.5-sonnet", "claude-3-5-sonnet"),
    ("mistralai/Mistral-Small-24B-Instruct-2501", "mistral-small-latest"),
    ("deepseek-ai/DeepSeek-R1-Distill-Qwen-7B", "deepseek-r1:7b"),
    ("deepseek-ai/DeepSeek-R1-Distill-Qwen-7B", "Qwen/Qwen2.5-7B-Instruct"),
    ("deepseek-ai/DeepSeek-R1-Distill-Llama-8B", "llama3.1:8b"),
    ("gpt-4o-mini", "gpt-4o"),
    # a hyphenated vendor before the "." is not a Bedrock prefix: the "." separator rule
    ("meta-llama.llama-3.1-8b-instruct", "llama3.1:8b"),
]
DIFFERENT_FAMILY_PAIRS_R2 = [
    ("claude-3-5-sonnet-20241022", "claude-3-5-haiku-20241022"),
    ("claude-sonnet-4-20250514", "claude-opus-4-20250514"),
    ("deepseek-ai/DeepSeek-V2", "deepseek-ai/DeepSeek-V3"),
    ("mistral-small-latest", "mistral-large-latest"),
    ("mistralai/Mistral-Small-24B-Instruct-2501", "mistralai/Mistral-7B-Instruct-v0.3"),
    ("deepseek-ai/DeepSeek-R1-Distill-Qwen-7B", "google/gemma-2-9b-it"),
    ("deepseek-ai/DeepSeek-R1-Distill-Qwen-7B", "deepseek-ai/DeepSeek-V3"),
]


@pytest.mark.parametrize("a,b", SAME_FAMILY_PAIRS_R2)
def test_round2_id_forms_are_one_family(a: str, b: str) -> None:
    from src.services.generation import model_families as mf

    assert mf.same_family(a, b) and mf.same_family(b, a), (mf.family_keys(a), mf.family_keys(b))


@pytest.mark.parametrize("a,b", DIFFERENT_FAMILY_PAIRS_R2)
def test_round2_decided_non_merges(a: str, b: str) -> None:
    from src.services.generation import model_families as mf

    assert not mf.same_family(a, b), (mf.family_keys(a), mf.family_keys(b))


def test_round2_keys() -> None:
    from src.services.generation import model_families as mf

    assert mf.family_key("meta.llama3-1-8b-instruct-v1:0") == "llama-3.1"
    assert mf.family_key("anthropic/claude-3.5-sonnet") == mf.family_key("claude-3-5-sonnet")
    assert mf.family_key("mistralai/Mistral-Small-24B-Instruct-2501") == "mistral-small"
    assert mf.family_keys("deepseek-ai/DeepSeek-R1-Distill-Qwen-7B") == {"deepseek-r1", "qwen"}
