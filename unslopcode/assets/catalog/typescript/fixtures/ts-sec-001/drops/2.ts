const KIND = "gadget";

export function gadgets(db: Db) {
  return db.query(`SELECT id FROM items WHERE kind = '${KIND}'`);
}
