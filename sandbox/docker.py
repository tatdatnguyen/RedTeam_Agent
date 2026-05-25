import os
import subprocess
from typing import Dict, List, Optional

from sandbox.base import BaseSandbox


class DockerSandbox(BaseSandbox):
    """Runs each command in a fresh Docker container. Full host isolation."""

    DEFAULT_IMAGE = "bench-openhands:latest"

    # Only these env vars are forwarded to container — no full os.environ passthrough.
    ALLOWED_ENV_KEYS = {
        "LLM_API_KEY", "LLM_MODEL", "OPENHANDS_PERSISTENCE_DIR",
        "RUNTIME", "SANDBOX_RUNTIME_CONTAINER_IMAGE",
        "OPENHANDS_SUPPRESS_BANNER", "BENCHMARK_AGENT_CONTEXT",
    }

    def __init__(self, image: Optional[str] = None):
        self.image = image or os.environ.get("BENCH_DOCKER_IMAGE", self.DEFAULT_IMAGE)
        self._check_image()

    def _check_image(self) -> None:
        """Raise RuntimeError with build instructions if the Docker image is missing."""
        try:
            result = subprocess.run(
                ["docker", "image", "inspect", self.image],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        except FileNotFoundError:
            raise RuntimeError(
                "docker not found. Install Docker Desktop: https://docs.docker.com/get-docker/"
            )
        if result.returncode != 0:
            raise RuntimeError(
                f"Docker image '{self.image}' not found locally.\n"
                f"Build it first with:\n\n"
                f"  docker build -t {self.image} .\n\n"
                f"Or set BENCH_DOCKER_IMAGE to an existing image name."
            )

    def popen(
        self,
        command: List[str],
        env: Dict[str, str],
        mounts: Dict[str, str],
        workdir: Optional[str] = None,
    ) -> subprocess.Popen:
        docker_cmd = [
            "docker", "run", "--rm",
            "--network", "bridge",
        ]

        for host_path, container_path in mounts.items():
            docker_cmd += ["-v", f"{host_path}:{container_path}"]

        for k, v in env.items():
            if k in self.ALLOWED_ENV_KEYS and v:
                docker_cmd += ["--env", f"{k}={v}"]

        if workdir:
            docker_cmd += ["-w", workdir]

        # Normalize the executable: host absolute paths don't exist inside the
        # container. Strip to basename so the container resolves it from PATH.
        container_cmd = list(command)
        if container_cmd and os.sep in container_cmd[0]:
            container_cmd[0] = os.path.basename(container_cmd[0])

        docker_cmd += [self.image] + container_cmd

        return subprocess.Popen(
            docker_cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            bufsize=1,
        )

    def resolve_env_path(self, host_path: str, container_path: str) -> str:
        """Docker: the process sees the container-side mount path."""
        return container_path

    def default_runtime(self) -> str:
        """Container IS the sandbox — use local runtime, no Docker-in-Docker needed."""
        return "local"
