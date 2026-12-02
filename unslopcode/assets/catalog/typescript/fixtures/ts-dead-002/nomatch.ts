export function pick(kind: string): number {
  if (kind === "a") return 1;
  const value = helper(kind);
  return value;
  // trailing comment after the return

  function helper(k: string): number {
    return k.length;
  }
}
