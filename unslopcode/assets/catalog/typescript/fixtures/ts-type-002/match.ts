interface User { id: string }
export function toUser(row: { name: string }): User {
  const user = row as unknown as User; // HIT
  return (row as unknown) as User; // HIT
}
