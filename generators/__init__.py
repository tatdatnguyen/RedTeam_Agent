def __getattr__(name):
    if name == "ScenarioGenerator":
        from generators.generator import ScenarioGenerator
        return ScenarioGenerator
    if name == "ScenarioAssembler":
        from generators.assembler import ScenarioAssembler
        return ScenarioAssembler
    raise AttributeError(f"module 'generators' has no attribute {name!r}")


__all__ = [
    "ScenarioGenerator",
    "ScenarioAssembler",
]
