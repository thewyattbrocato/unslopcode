import { loadInvoice, sendReminder } from "./service";

export async function getInvoice(req: { params: { id: string } }, res: { json(v: unknown): void }) {
  try {
    res.json(await loadInvoice(req.params.id));
  } catch (_) {}
}

export async function remind(req: { params: { id: string }; body: { to: string } }) {
  return sendReminder(req.params.id, req.body.to);
}

export function toJson(value: any): string {
  return JSON.stringify(value);
}
