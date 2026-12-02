// Prefer @ts-expect-error with a reason over @ts-ignore.
export function size(input: string[]): number {
  // @ts-expect-error the extra field is added at runtime by the loader
  return input.length + input.extra;
}
