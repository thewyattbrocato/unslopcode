// Callers may pass any string here.
export function parse(raw: string): unknown {
  const data: unknown = JSON.parse(raw);
  const any = "any";
  return { data, any };
}
