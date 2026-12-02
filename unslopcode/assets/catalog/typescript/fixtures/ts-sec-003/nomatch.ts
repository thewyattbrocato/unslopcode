// Agent-written fixture. Look-alikes: argument lists, constant commands, RegExp exec and a database exec.
import { exec, execFile, execFileSync, spawn } from "node:child_process";

export function archive(name: string) {
  execFile("tar", ["czf", `${name}.tgz`, name]);
}

export function listDir(path: string) {
  return execFileSync("ls", ["-l", path]);
}

export function deploy(target: string) {
  spawn("deploy", [target], { shell: false });
}

export function version() {
  exec("git --version");
}

export function firstWord(text: string) {
  return /\w+/.exec(`${text} `);
}

export function listLong() {
  exec("ls " + "-l");
}

export function status() {
  exec(`git status`);
}

declare const db: { exec(sql: string): void };

export function remove(id: number) {
  db.exec(`DELETE FROM t WHERE id = ${id}`);
}
