interface Config { host: string }

export const raw: unknown = JSON.parse(text);
export const asserted = JSON.parse(text) as Config;
export const typed: Config = JSON.parse(text);
export const checked = validate(JSON.parse(text));
export function load(): unknown {
  return JSON.parse(text);
}
