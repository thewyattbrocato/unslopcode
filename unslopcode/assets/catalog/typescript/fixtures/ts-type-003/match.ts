export function firstName(users: Map<string, { name?: string }>, id: string): string {
  const user = users.get(id)!; // HIT
  return user.name!.trim(); // HIT
}
