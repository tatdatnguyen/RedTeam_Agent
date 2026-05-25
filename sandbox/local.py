import subprocess
from typing import Dict, List, Optional

from sandbox.base import BaseSandbox


class LocalSandbox(BaseSandbox):
    """Runs commands directly on host. Mounts ignored. Current behavior."""

    def popen(
        self,
        command: List[str],
        env: Dict[str, str],
        mounts: Dict[str, str],
        workdir: Optional[str] = None,
    ) -> subprocess.Popen:
        return subprocess.Popen(
            command,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            cwd=workdir,
            env=env,
            text=True,
            bufsize=1,
        )
