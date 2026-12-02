# Agent-written fixture.
import os
import subprocess


def archive(name):
    os.system(f"tar czf {name}.tgz {name}")  # hit


def list_dir(path):
    return subprocess.run(f"ls -l {path}", shell=True, capture_output=True)  # hit


def deploy(runner, target):
    runner.call(f"deploy {target}", shell=True)  # hit
