interface Db { query(sql: string, params?: unknown[]): Promise<unknown> }
declare function sql(strings: TemplateStringsArray, ...values: unknown[]): string;
export async function findUser(db: Db, id: string, table: string) {
  await db.query("SELECT * FROM users WHERE id = $1", [id]);
  await db.query(`SELECT * FROM users WHERE id = $1`, [id]);
  await db.query(sql`SELECT * FROM users WHERE id = ${id}`);
  console.info(`selected ${table}`);
  return `SELECT count(*) FROM ${table}`;
}
