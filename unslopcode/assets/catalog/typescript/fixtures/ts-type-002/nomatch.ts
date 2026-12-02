interface User { id: string }
export function toUser(row: unknown): User {
  const value = row as unknown;
  if (typeof row === "object" && row !== null && "id" in row) {
    return { id: String(row.id) };
  }
  return value as User;
}
