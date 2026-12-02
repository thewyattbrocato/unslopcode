export const db = {
  invoices: {
    async find(id: string) { return { id, status: "open" }; },
    async update(id: string, fields: object) { return { id, ...fields }; },
  },
};
export const mailer = { async send(to: string, text: string) { return { to, text }; } };
export const log = { error(message: string, context: object) { process.stderr.write(`${message} ${JSON.stringify(context)}\n`); } };
