"""026 FR-026.42 (FTID I18): the ``jlens`` member of ``X-miLLM-Steering`` as miServer 048 writes it
(``serialize_steering_header``: ``id`` a quoted String, ``primitive`` and ``gate`` Tokens, ``layers``
an Integer, ``override`` a bare true boolean)."""

from __future__ import annotations

from src.services.generation import rules, steering

JP = "jp_0123456789ab"
JLENS = steering.Expected("jlens", profile_id=JP)
NONE = steering.Expected("none")


def header(pid: str = JP, extra: str = "") -> str:
    return f'jlens;id="{pid}";primitive=additive;layers=2;gate=go{extra}'


def test_the_048_grammar_parses() -> None:
    (item,) = steering.parse_steering_header(header(extra=";override;identity=match")).items
    assert item.kind == "jlens"
    assert item.params == {
        "id": JP,
        "primitive": "additive",
        "layers": 2,
        "gate": "go",
        "override": True,
        "identity": "match",
    }


def test_the_same_id_matches() -> None:
    assert steering.check_header(JLENS, header()).result == "match"


def test_another_id_is_a_mismatch_named_id() -> None:
    check = steering.check_header(JLENS, header("jp_ffffffffffff"))
    assert (check.result, check.reasons) == ("mismatch", ("id",))


def test_changed_is_a_mismatch() -> None:
    check = steering.check_header(JLENS, header(extra=";changed"))
    assert (check.result, check.reasons) == ("mismatch", ("changed",))


def test_a_jlens_member_on_an_unsteered_side_is_a_mismatch() -> None:
    """PD-048-7 not honoured: the unsteered side reports the active profile → discarded."""
    check = steering.check_header(NONE, header())
    assert check.result == "mismatch" and "kind" in check.reasons
    check = steering.check_header(NONE, "none, " + header())
    assert check.result == "mismatch" and check.reasons == ("extra_items",)


def test_an_sae_member_on_a_jlens_side_is_a_mismatch() -> None:
    check = steering.check_header(
        JLENS, 'inline;sae="s";layer=1;features=1;hash="sha256:' + "0" * 64 + '"'
    )
    assert check.result == "mismatch" and "kind" in check.reasons


def test_unknown_stays_unreported() -> None:
    assert steering.check_header(JLENS, "unknown;reason=read_failed").result == "unreported"


def test_a_jlens_side_sends_no_steering_field() -> None:
    overrides = rules.body_overrides(
        "jlens",
        profile_name="capital-swap",
        sae_id=None,
        features=[],
        steering_supported=True,
        is_millm=True,
    )
    assert overrides == {}


def test_the_effective_set_and_snapshot_expectation_carry_the_id() -> None:
    effective = rules.resolve_effective_set(
        {"kind": "jlens", "profile_id": JP}, {"id": JP, "name": "capital-swap", "active": True}
    )
    assert (effective.kind, effective.profile_id, effective.set_hash()) == ("jlens", JP, None)
    assert effective.expected() == JLENS.__class__(
        "jlens", profile_name="capital-swap", profile_id=JP
    )
    stored = steering.expected_from(
        "jlens",
        profile_name="capital-swap",
        intensity=None,
        sae_id=None,
        layer=None,
        features=[],
        set_hash=None,
        profile_id=JP,
    )
    assert steering.check_header(stored, header()).result == "match"
    assert steering.check_header(stored, header("jp_ffffffffffff")).reasons == ("id",)


def test_a_jlens_side_is_not_comparable_with_an_sae_side() -> None:
    import pytest

    jl = rules.EffectiveSet("jlens", profile_id=JP)
    sae = rules.EffectiveSet("inline", sae_id="s", layer=1, features={3: 1.0})
    with pytest.raises(rules.NotComparable):
        rules.differing_indices(jl, sae)
