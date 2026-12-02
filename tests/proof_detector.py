"""Real-tool proof (agent-written): compare detect.py counts with a direct run of each tool.

    python3 -I tests/proof_detector.py REPO CHECKS_FILE [CHECKS_FILE ...]

Not part of `make check` and not run by unittest: it needs the real tools on PATH
(set PATH for that one command only). Run it on a throwaway clone, never on a real
project. The direct commands use the same flags as detect.py: eslint gets the check's
rules as --rule flags, and an ast-grep rule in TypeScript, Tsx or JavaScript runs once
per ast-grep language of the catalog languages in the check's scope.languages (the
table below is written out here, not taken from detect.py). vulture is run on the tracked Python files with its own
confidence floor and kinds read from the check's ref, knip with the issue types of the ref and its JSON reporter, a Python
check script as `python3 -I -B SCRIPT --json .` and a Node check script (.mjs) under `node --permission` with read access to
the repository and the script, which is how detect.py starts each of them. A direct run that exits 8
(ast-grep cannot compile the rule in that language, as `ts-type-007`'s angle-bracket
assertion in Tsx) is printed and counted as 0; any other exit code but 0 and 1 is a
mismatch. A second, independent leg (`split_problems`) judges the detector's `out_of_scope`, `excluded` and `hits` from
the direct run's paths and the check's scope alone, with its own glob matcher and test-file rule; a row it faults is a mismatch.
Exit 0 when every row matched, 1 on a mismatch, 2 when the detector did not run a
check (it was skipped, so nothing was compared: inconclusive, never a match).
"""
import glob
import json
import os
import re
import shutil
import subprocess
import sys
from collections import Counter

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, os.path.join(os.path.dirname(glob.glob(os.path.join(ROOT, "*", "SKILL.md"))[0]), "scripts"))
import detect  # noqa: E402


CATALOG_LANGUAGES = {"typescript": ["TypeScript", "Tsx"], "javascript": ["JavaScript"]}


def ast_grep_argvs(check):
    """One argv per language run; any other rule, or a check with no scope.languages, runs once as written."""
    text = open(check["rule_file"], encoding="utf-8").read()
    declared = re.search(r"^language:\s*(\w+)", text, re.M)
    languages = sorted({lang for name in check["scope"]["languages"] for lang in CATALOG_LANGUAGES.get(name, [])})
    if not declared or declared.group(1) not in ("TypeScript", "Tsx", "JavaScript") or not languages:
        return [["ast-grep", "scan", "--rule", check["rule_file"], "--json=compact", "."]]
    return [["ast-grep", "scan", "--inline-rules", re.sub(r"^language:.*$", f"language: {lang}", text, count=1, flags=re.M),
             "--json=compact", "."] for lang in languages]


def direct_argvs(check):
    if check["tool"] == "ruff":
        return [["ruff", "check", "--select", ",".join(check["refs"]), "--output-format", "json",
                 "--no-cache", "--no-fix", "--exit-zero", "."]]
    if check["tool"] == "eslint":
        rules = [arg for ref in sorted(check["refs"]) for arg in ("--rule", f"{ref}: error")]
        return [["eslint", ".", "--format", "json", "--no-cache", *rules]]
    return ast_grep_argvs(check)


VULTURE_LINE = re.compile(r"^(?P<file>.+):(?P<line>\d+): (?P<message>.+) \((?P<confidence>\d+)% confidence(?:, \d+ lines?)?\)$")


def vulture_paths(check, root):
    """vulture on every tracked Python file (it needs them all to tell what is unused), keeping the check's floor and kinds."""
    floors = [int(ref.partition("=")[2]) for ref in check["refs"] if ref.startswith("min-confidence=")]
    kinds = {ref.partition("=")[2] for ref in check["refs"] if ref.startswith("kind=")}
    listed = subprocess.run(["git", "ls-files", "-z", "--", "*.py"], cwd=root, capture_output=True, check=True).stdout
    files = [name for name in listed.decode("utf-8").split("\0") if name]
    if not files:
        return []
    done = subprocess.run(["vulture", "--min-confidence", str(floors[0]), *files], cwd=root, capture_output=True)
    if done.returncode not in (0, 3):
        raise SystemExit(f"{check['id']}: vulture exited {done.returncode}: {done.stderr.decode('utf-8', 'replace')[-200:]}")
    paths = []
    for line in done.stdout.decode("utf-8", "replace").splitlines():
        found = VULTURE_LINE.match(line)
        asked = re.match(r"unused (\w+) ", found["message"]) if found else None
        if found and int(found["confidence"]) >= floors[0] and (not kinds or (asked and asked.group(1) in kinds)):
            paths.append(detect.relative_path(root, found["file"]))
    return paths


def knip_paths(check, root):
    """knip's JSON report for the issue types of the check's ref, one path per reported item."""
    types = [name for name in ",".join(check["refs"]).replace("--include ", "").split(",") if name]
    done = subprocess.run(["knip", "--no-progress", "--reporter", "json", "--include", ",".join(types)],
                          cwd=root, capture_output=True)
    if done.returncode not in (0, 1):
        raise SystemExit(f"{check['id']}: knip exited {done.returncode}: {done.stderr.decode('utf-8', 'replace')[-200:]}")
    report = json.loads(done.stdout or b'{"issues": []}')
    return [detect.relative_path(root, issue["file"]) for issue in report["issues"] for kind in types for _ in issue.get(kind, [])]


def script_paths(check, root):
    """A check script run on its own, the way detect.py starts it: Python as `-I -B SCRIPT --json .`, Node under --permission."""
    script = os.path.realpath(check["rule_file"])
    if check["tool"] == "node":
        argv = ["node", "--permission", f"--allow-fs-read={os.path.realpath(root)}", f"--allow-fs-read={script}", script, "--json", "."]
        env = {name: value for name, value in os.environ.items() if not name.startswith("NODE_")}
    else:
        argv, env = [sys.executable, "-I", "-B", script, "--json", "."], None
    done = subprocess.run(argv, cwd=root, capture_output=True, env=env)
    if done.returncode not in (0, 1, 2):
        raise SystemExit(f"{check['id']}: {os.path.basename(script)} exited {done.returncode}: {done.stderr.decode('utf-8', 'replace')[-200:]}")
    return [detect.relative_path(root, item["file"]) for item in json.loads(done.stdout)["findings"]]


# The independent leg. It reads the direct tool's paths and the check's scope as data and nothing else from detect: the glob
# matcher, the test-file rule and the folder names below are written out here, not taken from detect.py or inventory.py.
TEST_FOLDERS = {"tests", "test", "__tests__", "spec", "e2e"}
TEST_FILE = re.compile(r"^test_.*\.py$|_test\.(py|go)$|^conftest\.py$|\.(test|spec)\.\w+$")
NOT_SOURCE_FOLDERS = {  # a folder that makes a path vendored, generated, a fixture or a secret before it can be a test
    "node_modules", "vendor", "vendored", "third_party", "third-party", "thirdparty", "bower_components", ".yarn", "pods",
    "site-packages", ".venv", "venv", "dist", "generated", "__generated__", ".next", "coverage",
    "fixtures", "fixture", "__fixtures__", "testdata", "test-data", "test_data", "playground", "playgrounds", "__mocks__",
    "__snapshots__", ".ssh", ".aws", ".gnupg", ".kube", ".secrets",
}
GENERATED_FILE = re.compile(
    r"^(package-lock\.json|npm-shrinkwrap\.json|yarn\.lock|pnpm-lock\.yaml|bun\.lockb?|poetry\.lock|uv\.lock|Pipfile\.lock"
    r"|Cargo\.lock|go\.sum|Gemfile\.lock|composer\.lock)$|\.min\.(js|css)$|\.map$|\.pb\.go$|_pb2(_grpc)?\.pyi?$"
    r"|\.generated\.\w+$|\.g\.dart$")
SECRET_FILE = re.compile(
    r"^(\.env.*|.*\.env|\.netrc|\.npmrc|\.pypirc|\.pgpass|\.htpasswd|\.git-credentials|\.dockercfg|id_(rsa|dsa|ecdsa|ed25519)"
    r"|credentials|kubeconfig|(secrets?|credentials?)\.(json|ya?ml|toml|ini|txt)|service[-_]?account.*\.json"
    r"|.*\.(pem|key|p8|p12|pfx|ppk|jks|keystore|kdbx|gpg|tfstate|tfvars))$", re.I)


def glob_regex(pattern):
    """A scope glob as a regular expression: `*` and `?` stay inside a segment, `**` spans segments, a trailing `/` is `/**`."""
    pattern = re.sub(r"^(\./)+", "", pattern).lstrip("/")
    if pattern.endswith("/"):
        pattern += "**"
    parts = [part for part in pattern.split("/") if part]
    out = []
    for number, part in enumerate(parts):
        last = number == len(parts) - 1
        if part == "**":
            out.append(".+" if last else "(?:[^/]+/)*")
        else:
            out.append("".join("[^/]*" if c == "*" else "[^/]" if c == "?" else re.escape(c) for c in re.sub(r"\*+", "*", part))
                       + ("" if last else "/"))
    return re.compile("".join(out) + r"\Z", re.S)


def looks_like_a_test(path):
    parts = path.lower().split("/")
    return bool(set(parts[:-1]) & TEST_FOLDERS or TEST_FILE.search(parts[-1]))


def split_problems(check, paths, got):
    """What the detector's `out_of_scope`, `excluded` and `hits` cannot be, given only the direct run's paths and the scope.

    out_of_scope is exact. `excluded: test` must lie between the paths that are surely tests (a test file in no folder that
    would make it something else) and the paths that could be; a check that targets tests excludes none. `hits` cannot
    exceed the in-scope paths that are not excluded, and is not 0 while one is left. Not exact: other classes of file
    (generated by header, untracked, ignored) are told apart by content or by git, which a path cannot show.
    """
    scope = check["scope"]
    include = [glob_regex(pattern) for pattern in scope["paths"]]
    exclude = [glob_regex(pattern) for pattern in scope["exclude"]]
    inside = [p for p in paths if (not include or any(r.match(p) for r in include)) and not any(r.match(p) for r in exclude)]
    problems = []
    if got["out_of_scope"] != len(paths) - len(inside):
        problems.append(f"out_of_scope: detector {got['out_of_scope']}, paths outside the scope {len(paths) - len(inside)}")
    could = sum(looks_like_a_test(p) for p in inside)
    surely = sum(looks_like_a_test(p) and not set(p.lower().split("/")[:-1]) & NOT_SOURCE_FOLDERS
                 and not GENERATED_FILE.search(p.rsplit("/", 1)[-1]) and not SECRET_FILE.match(p.rsplit("/", 1)[-1]) for p in inside)
    targets_tests = bool(scope["paths"]) and all(looks_like_a_test(re.sub(r"[*?]+", "x", pattern.lstrip("./")))
                                                 for pattern in scope["paths"])
    tests = got["excluded"].get("test", 0)
    if targets_tests and tests:
        problems.append(f"excluded test: {tests}, but the check targets tests, so a test file is evidence")
    elif not targets_tests and not surely <= tests <= could:
        problems.append(f"excluded test: detector {tests}, the in-scope paths hold between {surely} and {could} test files")
    left = len(inside) - sum(got["excluded"].values())
    if got["hits"] > max(left, 0):
        problems.append(f"hits: detector {got['hits']}, but only {max(left, 0)} in-scope paths are left after the exclusions")
    if left > 0 and got["hits"] == 0:
        problems.append(f"hits: detector reports no hit, yet {left} in-scope paths are not excluded")
    return problems


def direct_paths(check, root):
    """Relative paths of the diagnostics a direct run reports for this check."""
    if check["tool"] == "vulture":
        return vulture_paths(check, root)
    if check["tool"] == "knip":
        return knip_paths(check, root)
    if check["tool"] in ("script", "node"):
        return script_paths(check, root)
    paths = []
    for argv in direct_argvs(check):
        done = subprocess.run(argv, cwd=root, capture_output=True)
        if done.returncode == 8 and check["tool"] == "ast-grep":
            print(f"{check['id']}\tnote: a direct run exited 8 (rule does not compile in that language), counted as 0")
        elif done.returncode not in (0, 1):
            raise SystemExit(f"{check['id']}: {argv[0]} exited {done.returncode}: {done.stderr.decode('utf-8', 'replace')[-200:]}")
        out = json.loads(done.stdout or b"[]")
        if check["tool"] == "ruff":
            paths += [detect.relative_path(root, o["filename"]) for o in out if o.get("code")]
        elif check["tool"] == "eslint":
            paths += [detect.relative_path(root, r["filePath"]) for r in out for m in r["messages"] if m.get("ruleId") in check["refs"]]
        else:
            paths += [detect.relative_path(root, o["file"]) for o in out]
    return paths


def main(root, check_files):
    checks = detect.load_checks(check_files)
    result = detect.detect(root, checks)
    for tool, info in result["tools"].items():
        print(f"tool {tool}: {info['status']} {info['version']} {shutil.which(tool) or ''} {info['note']}")
    by_id = {c["id"]: c for c in result["checks"]}
    bad = skipped = 0
    print(f"detector status: {result['status']}")
    for check in checks:
        got = by_id.get(check["id"])
        if got is None:  # the detector did not run it, so nothing was compared: inconclusive, never a match
            print(f"{check['id']}\tSKIPPED by detector (inconclusive: nothing was compared)")
            skipped += 1
            continue
        paths = direct_paths(check, root)
        problems = split_problems(check, paths, got)
        ok = len(paths) == got["diagnostics"] and not problems
        bad += not ok
        where = Counter(p.split("/")[0] if "/" in p else "." for p in paths)
        print(f"{check['id']}\t{check['tool']}\tdirect={len(paths)}\tdetector={got['diagnostics']}\t"
              f"hits={got['hits']}\tout_of_scope={got['out_of_scope']}\texcluded={json.dumps(got['excluded'], sort_keys=True)}\t"
              f"top_dirs={json.dumps(dict(sorted(where.items())), sort_keys=True)}\t"
              f"split={'OK' if not problems else 'MISMATCH: ' + '; '.join(problems)}\t{'MATCH' if ok else 'MISMATCH'}")
    return 2 if skipped else 1 if bad else 0  # 0 every row matched, 1 a mismatch, 2 inconclusive: a check was not compared


if __name__ == "__main__":
    sys.exit(main(os.path.abspath(sys.argv[1]), sys.argv[2:]))
