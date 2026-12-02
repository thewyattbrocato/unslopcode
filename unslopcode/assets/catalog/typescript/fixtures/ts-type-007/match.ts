interface Config { host: string; port: number }

export const direct = {} as Config; // HIT
export const angle = <Config>{}; // HIT
export const spaced = { } as Config; // HIT
export function build(): Config {
  return {} as Config; // HIT
}
export const wrapped = Object.freeze({} as Config); // HIT
export const index = {} as Record<string, number>; // HIT
