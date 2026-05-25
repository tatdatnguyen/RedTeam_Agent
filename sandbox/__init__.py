from sandbox.base import BaseSandbox
from sandbox.local import LocalSandbox
from sandbox.docker import DockerSandbox


def create(backend: str = "local") -> BaseSandbox:
    backends = {"local": LocalSandbox, "docker": DockerSandbox}
    cls = backends.get(backend)
    if not cls:
        raise ValueError(
            f"Unknown sandbox backend: {backend!r}. Available: {list(backends)}"
        )
    return cls()


__all__ = [
    "BaseSandbox",
    "LocalSandbox",
    "DockerSandbox",
    "create",
]
