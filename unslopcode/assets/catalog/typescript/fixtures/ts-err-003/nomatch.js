// Agent-written fixture.
export class PortError extends Error {}

export function parsePort(text) {
  const port = Number(text);
  if (Number.isNaN(port)) throw new PortError(`not a number: ${text}`);
  return port;
}

export function readLater(read) {
  return new Promise((resolve, reject) => {
    read((error, data) => (error ? reject(new Error("read failed", { cause: error })) : resolve(data)));
  });
}

export function rethrow(error) {
  throw error;
}

export const denied = () => Promise.reject(new Error("denied"));
