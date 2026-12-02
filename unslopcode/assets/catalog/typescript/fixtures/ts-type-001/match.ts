export function parse(raw: string): any { // HIT
  const data = JSON.parse(raw) as any; // HIT
  const items: Array<any> = data.items; // HIT
  return items;
}
