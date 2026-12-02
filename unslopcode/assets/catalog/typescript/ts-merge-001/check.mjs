#!/usr/bin/env node
/*
ts-merge-001: an unresolved merge conflict left in a TypeScript or JavaScript file.

    node check.mjs [--json] [--exclude GLOB] [PATH ...]

A merge that stops on a conflict writes three kinds of marker line into the file: one that starts with seven `<`,
one that is exactly seven `=`, and one that starts with seven `>`, each at the start of its line. This check
reports one finding for each complete block, on the line of the opening marker. A block is an opening marker,
a later line of exactly `=======` and a later closing marker; a base section (`|||||||`) between them is
allowed. An opening marker with no later divider and closer, a lone divider, an indented marker and a run of
more or fewer characters are not reported. A second opening marker before the first block closes replaces it.

It reads text, never syntax: a block inside a template literal or a string (test data for a merge tool, a
documentation snippet) is reported like any other, and the card's drop_when says so. A TypeScript or
JavaScript file does not parse while it holds a block, so a tool that parses the file stops at the first one.

PATH is a file or a directory (default: the current directory; write `--` before a PATH that starts with a
dash). A directory is searched for .ts .tsx .mts .cts .js .jsx .mjs and .cjs files; hidden directories,
node_modules and symbolic links are skipped. A file named on the command line is read whatever its suffix.
--exclude (repeatable) skips paths that match a glob written with `/`, where `*` matches any run of
characters, `/` included, and `?` one character. Exit status: 0 clean (every file was checked and nothing was
found), 1 findings (nothing was left unchecked), 2 inconclusive (a path was left unchecked, so the run cannot
call the tree clean; the findings it did make are still printed) or bad usage. With --json the script prints
one JSON object (check, findings, unchecked, status, reasons) and exits with the same status. Listed as
unchecked: a file that is not a regular file, cannot be read, is not valid UTF-8 or is larger than 2,000,000
bytes, and a directory that cannot be listed. Node's built-in modules only, no network, and it reads files
and never runs them or writes anything.
*/
import fs from "node:fs";
import path from "node:path";

const CHECK_ID = "ts-merge-001";
const STATUS_EXIT = { clean: 0, findings: 1, inconclusive: 2 };
const MAX_BYTES = 2_000_000;
const SUFFIXES = new Set([".ts", ".tsx", ".mts", ".cts", ".js", ".jsx", ".mjs", ".cjs"]);
const SKIP_DIRS = new Set(["node_modules"]);
const OPENER = /^<{7}(?: |$)/;
const DIVIDER = /^={7}$/;
const CLOSER = /^>{7}(?: |$)/;
const USAGE = `usage: check.mjs [-h] [--json] [--exclude GLOB] [PATH ...]

${CHECK_ID}: an unresolved merge conflict left in a TypeScript or JavaScript file.

  PATH            a file or a directory (default: the current directory; write -- before a PATH that starts with a dash)
  --json          print one JSON object and exit with the status
  --exclude GLOB  skip paths matching this glob (repeatable; * matches any run of characters, / included)
`;

function conflicts(text) {
  const found = [];
  let opener = 0;
  let divider = 0;
  text.split("\n").forEach((raw, index) => {
    const line = raw.endsWith("\r") ? raw.slice(0, -1) : raw;
    const number = index + 1;
    if (OPENER.test(line)) {
      opener = number;
      divider = 0;
    } else if (opener && !divider && DIVIDER.test(line)) {
      divider = number;
    } else if (opener && divider && CLOSER.test(line)) {
      found.push([opener, `unresolved merge conflict: the block from line ${opener} to line ${number} still holds its conflict markers`]);
      opener = 0;
      divider = 0;
    }
  });
  return found;
}

// --- command line, the same in every check script ---------------------------------------------------

function plain(given) {
  const normal = path.normalize(given);
  return normal.length > 1 && normal.endsWith(path.sep) ? normal.slice(0, -1) : normal;
}

function globPattern(glob) {
  const body = [...glob].map((char) => (char === "*" ? ".*" : char === "?" ? "." : char.replace(/[.+^${}()|[\]\\]/g, "\\$&")));
  return new RegExp(`^${body.join("")}$`, "s");
}

function scriptFiles(paths, excludes, unreadable) {
  const files = [];
  const walk = (directory) => {
    let entries;
    try {
      entries = fs.readdirSync(directory, { withFileTypes: true });
    } catch {
      unreadable.push(plain(directory));
      return;
    }
    entries.sort((a, b) => (a.name < b.name ? -1 : a.name > b.name ? 1 : 0));
    for (const entry of entries) {
      if (entry.isDirectory()) {
        if (!entry.name.startsWith(".") && !SKIP_DIRS.has(entry.name)) walk(path.join(directory, entry.name));
      } else if (!entry.isSymbolicLink() && SUFFIXES.has(path.extname(entry.name))) {
        files.push(plain(path.join(directory, entry.name)));
      }
    }
  };
  for (const given of paths) {
    let isFile = false;
    try {
      isFile = fs.statSync(given).isFile();
    } catch {
      isFile = false;
    }
    if (isFile) files.push(plain(given));
    else walk(given);
  }
  return files.filter((file) => !excludes.some((pattern) => pattern.test(file.split(path.sep).join("/"))));
}

function checkFile(file) {
  // the findings in one file, or null when it is not a regular file of at most MAX_BYTES, cannot be read or is not valid UTF-8
  try {
    const info = fs.statSync(file);
    if (!info.isFile() || info.size > MAX_BYTES) return null;
    return conflicts(new TextDecoder("utf-8", { fatal: true }).decode(fs.readFileSync(file)));
  } catch {
    return null;
  }
}

function parse(argv) {
  const options = { json: false, excludes: [], paths: [] };
  for (let at = 0; at < argv.length; at += 1) {
    const word = argv[at];
    if (word === "--") {
      options.paths.push(...argv.slice(at + 1));
      break;
    } else if (word === "-h" || word === "--help") {
      options.help = true;
    } else if (word === "--json") {
      options.json = true;
    } else if (word === "--exclude" || word.startsWith("--exclude=")) {
      const value = word === "--exclude" ? argv[++at] : word.slice("--exclude=".length);
      if (value === undefined) return { error: "argument --exclude: expected one argument" };
      options.excludes.push(globPattern(value));
    } else if (word.startsWith("-") && word !== "-") {
      return { error: `unrecognized arguments: ${word}` };
    } else {
      options.paths.push(word);
    }
  }
  if (!options.paths.length) options.paths.push(".");
  return options;
}

function main(argv) {
  const options = parse(argv);
  if (options.error) {
    process.stderr.write(`${USAGE}check.mjs: error: ${options.error}\n`);
    return STATUS_EXIT.inconclusive;
  }
  if (options.help) {
    process.stdout.write(USAGE);
    return STATUS_EXIT.clean;
  }
  const missing = options.paths.find((given) => !fs.existsSync(given));
  if (missing !== undefined) {
    process.stderr.write(`check.mjs: error: no such path: ${missing}\n`);
    return STATUS_EXIT.inconclusive;
  }
  const unreadable = [];
  const unchecked = [];
  const found = [];
  for (const file of scriptFiles(options.paths, options.excludes, unreadable)) {
    const result = checkFile(file);
    if (result === null) unchecked.push(file);
    else found.push(...result.map(([line, message]) => ({ file, line, message })));
  }
  unchecked.push(...unreadable);
  const status = unchecked.length ? "inconclusive" : found.length ? "findings" : "clean";
  if (options.json) {
    const noun = unchecked.length === 1 ? "path" : "paths";
    const reasons = unchecked.length
      ? [{ kind: "unchecked", count: unchecked.length, message: `${unchecked.length} ${noun} could not be checked (unreadable, too large or not valid UTF-8)` }]
      : [];
    process.stdout.write(`${JSON.stringify({ check: CHECK_ID, findings: found, unchecked, status, reasons })}\n`);
    return STATUS_EXIT[status];
  }
  for (const file of unchecked) process.stderr.write(`${file}: not checked (unreadable, too large or not valid UTF-8)\n`);
  for (const { file, line, message } of found) process.stdout.write(`${file}:${line}: ${CHECK_ID}: ${message}\n`);
  if (unchecked.length) process.stderr.write(`${CHECK_ID}: inconclusive: ${unchecked.length} not checked, so this is not a clean result\n`);
  return STATUS_EXIT[status];
}

try {
  process.exitCode = main(process.argv.slice(2));
} catch (error) {
  // a crash must not exit 1, which means findings
  process.stderr.write(`${CHECK_ID}: could not finish: ${error?.name}: ${error?.message}\n`);
  process.exitCode = STATUS_EXIT.inconclusive;
}
