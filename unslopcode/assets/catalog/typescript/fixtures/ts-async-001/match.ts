import * as fs from "node:fs";
import { readFileSync } from "node:fs";
import { execSync } from "node:child_process";

export async function load(path: string) {
  const text = fs.readFileSync(path, "utf8"); // HIT
  fs.writeFileSync(path, text); // HIT
  return text;
}

export const read = async (path: string) => {
  return readFileSync(path); // HIT
};

export class Store {
  async save(path: string) {
    execSync("sync"); // HIT
    fs.statSync(path); // HIT
  }
}

export const handler = async function (path: string) {
  fs.existsSync(path); // HIT
};
