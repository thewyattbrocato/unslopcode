interface Config { host: string; port: number }

export const annotated: Config = { host: "localhost", port: 80 };
export const checked = { host: "localhost", port: 80 } satisfies Config;
export const frozen = {} as const;
export const opaque = {} as unknown;
export const partial: Partial<Config> = {};
export const filled = { host: "localhost" } as Config;
