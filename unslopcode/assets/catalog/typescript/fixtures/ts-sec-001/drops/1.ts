const TABLES = new Set(["items", "orders"]);

export function count(db: Db, table: string, sku: string) {
  if (!TABLES.has(table)) throw new Error(table);
  return db.query(`SELECT COUNT(*) FROM ${table} WHERE sku = $1`, [sku]);
}
