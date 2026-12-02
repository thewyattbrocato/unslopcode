const debuggerEnabled = false;
export function Total({ prices }: { prices: number[] }) {
  // debugger;
  return <p>{debuggerEnabled ? 0 : prices.length}</p>;
}
