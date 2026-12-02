"""Check the links of the public docs without opening the network.

    check_links.py FILE.md [FILE.md ...]
    check_links.py --hosts
    check_links.py --page-hosts

Markdown inline links (with or without a title), <autolinks> and bare URLs outside fenced code blocks are checked. A
fence opens with three or more backticks or tildes and closes only with the same character, at least as many times;
an opening line of backticks cannot carry a backtick after them (that is inline code). An absolute link must be
https, name a public host from ALLOWED_HOSTS, carry no credentials and no port, and its link text must
not be empty. A relative link must name a file that exists next to the page (a #fragment is ignored).
A file ending in .html is read as a built page instead: every href, src and srcset address in it is checked the same
way, where a root-relative address (/x) must name a file under the page's own folder and an absolute one must be https
to a host from ALLOWED_HOSTS or PAGE_HOSTS (the places the one-page site may name: the repository host, the owner's
site, the page's own address and the visitor counter's script host; `--page-hosts` lists every host a page may name, the docs hosts included).
A line of more than LINE_MAX characters outside a fence that holds a link opening, `](`, is a problem and is not scanned (the matching
slows with the square of its length).
Prints `FILE:LINE: problem` to stderr for every problem, `N links checked` to stdout, and exits 1 on
any problem, 2 on a usage error. `--hosts` prints the allowed hosts, one per line, so a review sees the list that is
enforced. Standard library only; it never connects to anything.

ALLOWED_HOSTS are documentation sites of tools and standards, a paper archive and public project sites:
places where a rule, a method or a measurement is published. No shop or book seller is on the list, so a
link to one fails here and the list is changed on purpose, in review. A host that serves many pages, such
as an encyclopedia or a DOI resolver, can point at anything: the review reads what each link names.
"""
from __future__ import annotations

import re
import sys
from html.parser import HTMLParser
from pathlib import Path

ALLOWED_HOSTS = frozenset({
    "docs.astral.sh", "docs.python.org", "peps.python.org", "eslint.org", "typescript-eslint.io",
    "eslint-community.github.io", "pylint.readthedocs.io", "docs.pytest.org", "www.typescriptlang.org",
    "knip.dev", "ast-grep.github.io", "nodejs.org", "arxiv.org", "doi.org", "cwe.mitre.org",
    "cheatsheetseries.owasp.org", "owasp.org", "agents.md", "www.cos.io", "www.gradeworkinggroup.org",
    "en.wikipedia.org", "semver.org", "testsmells.org", "google.github.io",
})


def own_address() -> str:
    """The page's own host, <skill folder>.wyattbrocato.site: the folder is read from the repository, not typed here."""
    found = sorted(Path(__file__).resolve().parents[1].glob("*/SKILL.md"))
    return f"{found[0].parent.name}.wyattbrocato.site" if len(found) == 1 else "wyattbrocato.site"


PAGE_HOSTS = frozenset({"github.com", "wyattbrocato.site", own_address(), "cloud.umami.is"})
PAGE_ALLOWED = ALLOWED_HOSTS | PAGE_HOSTS
FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})(.*)$")
# A line longer than this that holds a link opening is reported and not scanned: the pattern below backs off on a line of
# thousands of unfinished links or of spaces after one, and its time grows with the square of the line, so the length is
# what bounds it. A long line with no link opening in it is linear and is scanned.
LINE_MAX = 10000
INLINE = re.compile(r"""\[([^\[\]]*)\]\(\s*<?([^)\s>]*)>?(?:\s+(?:"[^"]*"|'[^']*'|\([^)]*\)))?\s*\)""")
BARE = re.compile(r"(?<![\w/])https?://[^\s<>)\]]+", re.IGNORECASE)
SCHEME = re.compile(r"^[A-Za-z][A-Za-z0-9+.-]*:")
HOST = re.compile(r"^(?=.{4,253}$)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z][a-z0-9-]*$")
IPV4 = re.compile(r"^\d+\.\d+\.\d+\.\d+$")


def problems_in(target: str, text: str, page: Path, hosts=ALLOWED_HOSTS, root: Path = None) -> list:
    """What is wrong with one link target; an empty list means it is fine. root: where a /x address is found."""
    if root is not None and target.startswith("/") and not target.startswith("//"):
        local = target.split("#", 1)[0].split("?", 1)[0].lstrip("/")
        try:
            missing = bool(local) and not (root / local).is_file()
        except OSError:
            missing = True
        return [f"root-relative link names a file that does not exist: {target}"] if missing else []
    if not SCHEME.match(target) or target.lower().startswith("c:\\"):
        local = target.split("#", 1)[0]
        try:
            missing = bool(local) and not (page.parent / local).exists()
        except OSError:  # a name too long for the file system cannot name a file
            missing = True
        return [f"relative link names a file that does not exist: {local}"] if missing else []
    found = []
    if not target.lower().startswith("https://"):
        return [f"link is not https: {target}"]
    authority = re.match(r"https://([^/?#]*)", target, re.IGNORECASE).group(1)
    if "@" in authority:
        return [f"link carries credentials: {target}"]
    host, _, port = authority.partition(":")
    host = host.lower()
    if port:
        found.append(f"link names a port: {target}")
    if not host or IPV4.match(host) or not HOST.match(host):
        found.append(f"link has no usable public host: {target}")
    elif host not in hosts:
        found.append(f"host {host} is not on the public allow list: {target}")
    return found


def fence_state(line: str, fence):
    """The fence a line leaves open: None outside one, else (character, length). A fence closes on the same character."""
    found = FENCE.match(line)
    if fence is None:
        if found and not (found.group(1)[0] == "`" and "`" in found.group(2)):
            return (found.group(1)[0], len(found.group(1)))
        return None
    closes = found and found.group(1)[0] == fence[0] and len(found.group(1)) >= fence[1] and not found.group(2).strip()
    return None if closes else fence


def check_file(page: Path) -> tuple:
    errors, count, fence = [], 0, None
    try:
        lines = page.read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeDecodeError) as error:
        return [f"{page.name}: cannot read the file ({error.__class__.__name__})"], 0
    for number, line in enumerate(lines, 1):
        was_open, fence = fence is not None, fence_state(line, fence)
        if was_open or fence is not None:
            continue
        if len(line) > LINE_MAX and "](" in line:
            errors.append(f"{page.name}:{number}: line is longer than {LINE_MAX} characters and holds a link, so its links are not checked; break it up")
            continue
        spans = []
        for match in INLINE.finditer(line):
            spans.append(match.span())
            count += 1
            if not match.group(1).strip():
                errors.append(f"{page.name}:{number}: link text is empty: {match.group(2)}")
            errors += [f"{page.name}:{number}: {p}" for p in problems_in(match.group(2), match.group(1), page)]
        for match in BARE.finditer(line):
            if any(start <= match.start() < end for start, end in spans):
                continue
            count += 1
            errors += [f"{page.name}:{number}: {p}" for p in problems_in(match.group().rstrip(".,;:"), "", page)]
    return errors, count


class PageLinks(HTMLParser):
    """Every address an HTML page names, with its line: href, src and each srcset candidate."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.found: list = []

    def handle_starttag(self, tag, attrs):
        for key, value in attrs:
            if value is None:
                continue
            if key in ("href", "src"):
                self.found.append((self.getpos()[0], value.strip()))
            elif key == "srcset":
                self.found += [(self.getpos()[0], item.split()[0]) for item in value.split(",") if item.strip()]


def check_html_file(page: Path) -> tuple:
    try:
        parser = PageLinks()
        parser.feed(page.read_text(encoding="utf-8"))
        parser.close()
    except (OSError, UnicodeDecodeError) as error:
        return [f"{page.name}: cannot read the file ({error.__class__.__name__})"], 0
    errors = []
    for number, target in parser.found:
        if target.startswith("#"):
            continue
        errors += [f"{page.name}:{number}: {p}" for p in problems_in(target, "", page, PAGE_ALLOWED, page.parent)]
    return errors, len(parser.found)


def main(argv: list) -> int:
    if argv == ["--hosts"]:
        print("\n".join(sorted(ALLOWED_HOSTS)))
        return 0
    if argv == ["--page-hosts"]:
        print("\n".join(sorted(PAGE_ALLOWED)))
        return 0
    if not argv:
        print("usage: check_links.py FILE.md [FILE.md ...]", file=sys.stderr)
        return 2
    errors, total = [], 0
    for name in argv:
        found, count = (check_html_file if name.endswith(".html") else check_file)(Path(name))
        errors += found
        total += count
    for error in errors:
        print(error, file=sys.stderr)
    print(f"{total} links checked")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
