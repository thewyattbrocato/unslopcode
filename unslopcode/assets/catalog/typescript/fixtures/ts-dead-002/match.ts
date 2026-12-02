export function pick(kind: string): number {
  switch (kind) {
    case "a":
      return 1;
      console.info("picked a"); // HIT
    case "b":
      break;
      kind = "c"; // HIT
  }
  for (const letter of kind) {
    continue;
    // comments are skipped
    console.info(letter); // HIT
  }
  throw new Error(kind);
  const unreachable = 2; // HIT
}
