function dispatch(op: string): number {
  switch (op) {
    case "add": return 1;
    case "sub": return 2;
  }
  return 0;
}
