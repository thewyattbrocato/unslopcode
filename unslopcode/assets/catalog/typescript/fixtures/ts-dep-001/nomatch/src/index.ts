import { readFileSync } from "node:fs";
import { z } from "zod";
import { toCents } from "./money.js";

const Row = z.object({ price: z.string() });

export function load(path: string): number[] {
  return readFileSync(path, "utf8").split("\n").map((line) => toCents(Row.parse({ price: line }).price));
}
