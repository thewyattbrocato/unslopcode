# Agent-written fixture. Look-alikes: shell=False and a database execute.
import subprocess


def archive(name):
    subprocess.run(["tar", "czf", f"{name}.tgz", name], check=True)


def list_dir(path):
    return subprocess.run(["ls", "-l", path], capture_output=True, check=True)


def deploy(target):
    subprocess.run(["deploy", target], shell=False, check=True)


def record(cursor, command):
    cursor.execute("INSERT INTO runs (command) VALUES (?)", (command,))
