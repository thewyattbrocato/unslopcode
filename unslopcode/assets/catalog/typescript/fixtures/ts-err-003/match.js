// Agent-written fixture.
export function parsePort(text) {
  const port = Number(text);
  if (Number.isNaN(port)) throw "port is not a number"; // HIT
  if (port < 1) throw { code: "EPORT", port }; // HIT
  return port;
}

export function readLater(read) {
  return new Promise((resolve, reject) => {
    read((error, data) => (error ? reject("read failed") : resolve(data))); // HIT
  });
}

export const denied = () => Promise.reject("denied"); // HIT
