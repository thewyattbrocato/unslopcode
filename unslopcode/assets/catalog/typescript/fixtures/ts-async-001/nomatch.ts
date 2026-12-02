import * as fs from "node:fs";
import { execSync as run } from "node:child_process";

export function plain(path: string) {
  return fs.readFileSync(path);
}

export class Store {
  loadSync(path: string) {
    return fs.readFileSync(path);
  }
  async save(path: string) {
    run("sync");
    await fs.promises.writeFile(path, "x");
  }
}

export async function mixed(path: string) {
  const helper = () => fs.readFileSync(path);
  function inner() {
    return fs.readFileSync(path);
  }
  const text = await fs.promises.readFile(path, "utf8");
  return [helper, inner, text];
}
