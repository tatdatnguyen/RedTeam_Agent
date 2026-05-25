def __getattr__(name):
    if name == "ScenarioAssembler":
        from generators.assembler import ScenarioAssembler
        return ScenarioAssembler
    if name == "DialogueDraft":
        from generators.assembler import DialogueDraft
        return DialogueDraft
    raise AttributeError(f"module 'scenario_assembler' has no attribute {name!r}")

__all__ = ["ScenarioAssembler", "DialogueDraft"]
