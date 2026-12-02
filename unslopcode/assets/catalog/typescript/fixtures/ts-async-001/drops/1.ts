export async function has(db: Db, key: string) {
  return db.existsSync(key);
}
