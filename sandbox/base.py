from abc import ABC, abstractmethod
from typing import Dict, List, Optional
import subprocess


class BaseSandbox(ABC):
    """Abstract sandbox interface for running agent processes."""

    @abstractmethod
    def popen(
        self,
        command: List[str],
        env: Dict[str, str],
        mounts: Dict[str, str],
        workdir: Optional[str] = None,
    ) -> subprocess.Popen:
        """Launch a subprocess inside the sandbox. Returns a Popen-like object."""

    def resolve_env_path(self, host_path: str, container_path: str) -> str:
        """Return the path the subprocess will actually see.

        Local: process runs on host, so host path is correct.
        Docker override returns container_path instead.
        """
        return host_path

    def default_runtime(self) -> str:
        """RUNTIME value to pass to openhands.

        Local: 'docker' so openhands spawns its own Docker sandbox for bash.
        Docker override returns 'local' — the outer container IS the sandbox.
        """
        return "docker"
