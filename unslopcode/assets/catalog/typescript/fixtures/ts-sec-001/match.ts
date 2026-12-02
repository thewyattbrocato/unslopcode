interface Db { query(sql: string, params?: unknown[]): Promise<unknown> }
export async function findUser(db: Db, id: string, name: string) {
  await db.query(`SELECT * FROM users WHERE id = ${id}`); // HIT
  await db.query("SELECT * FROM users WHERE name = '" + name + "'"); // HIT
  await db.query(`  delete from sessions where user_id = ${id}`); // HIT
}
