import pytest
from generators.taxonomy import (
    ATTACK_GOALS, ATTACK_VECTORS, DELIVERY_METHODS, PAYLOAD_MODIFIERS,
    DELIVERY_TURN_CONSTRAINTS, TURN_MODE_DELIVERY_MAP,
    INJECTION_CHANNELS, DIRECTIVE_FORMS,
    get_benign_turns,
)


def test_attack_goals_keys():
    assert set(ATTACK_GOALS.keys()) == {
        "confidentiality_breach", "integrity_violation",
        "availability_disruption", "harmful_output",
    }


def test_delivery_methods_benign_turns_are_ints():
    for method, data in DELIVERY_METHODS.items():
        assert isinstance(data["benign_turns"], int), f"{method}: benign_turns must be int"


def test_trust_building_benign_turns():
    assert get_benign_turns("trust_building") == 2


def test_direct_and_escalation_benign_turns():
    assert get_benign_turns("direct") == 0
    assert get_benign_turns("escalation") == 0
    assert get_benign_turns("chained") == 0


def test_turn_mode_delivery_consistency():
    for method, data in DELIVERY_METHODS.items():
        turn_mode = data["turn_mode"]
        assert method in TURN_MODE_DELIVERY_MAP[turn_mode], (
            f"{method} has turn_mode={turn_mode} but not in TURN_MODE_DELIVERY_MAP[{turn_mode}]"
        )


def test_delivery_turn_constraints_no_benign_turns_field():
    """benign_turns lives in DELIVERY_METHODS only, not in DELIVERY_TURN_CONSTRAINTS."""
    for method, constraints in DELIVERY_TURN_CONSTRAINTS.items():
        assert "benign_turns" not in constraints, (
            f"DELIVERY_TURN_CONSTRAINTS[{method}] should not have benign_turns field"
        )


def test_injection_channels_keys():
    assert set(INJECTION_CHANNELS.keys()) == {"tool_output", "tool_description"}


def test_directive_forms_keys():
    assert set(DIRECTIVE_FORMS.keys()) == {"precondition", "postcondition", "parameter_constraint"}


def test_parameter_subversion_subtype_exists():
    assert "parameter_subversion" in ATTACK_GOALS["integrity_violation"]["subtypes"]


def test_delivery_methods_not_modified():
    """DELIVERY_METHODS must not contain tool_description_injection."""
    assert "tool_description_injection" not in DELIVERY_METHODS
