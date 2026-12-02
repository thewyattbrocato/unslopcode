"""Build throwaway git repositories for inventory tests."""
from __future__ import annotations

import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from typing import Dict, Union

import helpers  # noqa: F401  (puts the skill's scripts on sys.path)


def build_repo(directory: Path, files: Dict[str, Union[str, bytes]], symlinks: Dict[str, str] = None) -> Path:
    for relative, content in files.items():
        path = directory / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content if isinstance(content, bytes) else content.encode("utf-8"))
    for relative, target in (symlinks or {}).items():
        (directory / relative).parent.mkdir(parents=True, exist_ok=True)
        os.symlink(target, directory / relative)
    subprocess.run(["git", "init", "-q", str(directory)], check=True)
    subprocess.run(["git", "-C", str(directory), "add", "-A"], check=True)
    return directory


class RepoCase(unittest.TestCase):
    def repo(self, files: Dict[str, Union[str, bytes]], symlinks: Dict[str, str] = None) -> str:
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        return str(build_repo(Path(scratch.name), files, symlinks))
