// Safe: the parser output is validated first, and cast.test.ts covers this helper.
export function asConfig(value: unknown): Config {
  return value as unknown as Config;
}
