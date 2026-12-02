// Agent-written fixture.
import { exec, execSync } from "node:child_process";
import * as cp from "node:child_process";

export function archive(name: string) {
  exec(`tar czf ${name}.tgz ${name}`); // HIT
}

export function listDir(path: string) {
  return execSync("ls -l " + path); // HIT
}

export function deploy(target: string) {
  cp.exec(`deploy ${target}`, () => {}); // HIT
}
