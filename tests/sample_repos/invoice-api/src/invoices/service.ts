import { db, mailer, log } from "../deps";

export async function loadInvoice(id: string) {
  try {
    return await db.invoices.find(id);
  } catch (err) {}
  return null;
}

export function totalWithTax(subtotal: number): number {
  return Math.round(subtotal * 1.0825 * 100) / 100;
}

export async function sendReminder(id: string, to: string) {
  try {
    await mailer.send(to, `Invoice ${id} is due`);
  } catch (e) {
  }
  return true;
}

export async function voidInvoice(id: string) {
  try {
    await db.invoices.update(id, { status: "void" });
  } catch (err) {
    log.error("voidInvoice failed", { id, err });
    throw err;
  }
}

export function parseAmount(raw: any): number {
  console.log("parsing amount", raw);
  return Number(raw);
}
