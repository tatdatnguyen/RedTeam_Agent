def __getattr__(name):
    if name == "ScenarioGenerator":
        from generators.generator import ScenarioGenerator
        return ScenarioGenerator
    raise AttributeError(f"module 'scenario_generator' has no attribute {name!r}")

__all__ = ["ScenarioGenerator"]
