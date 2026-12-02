export class Holder {
  value!: string;
}
export function firstName(users: Map<string, { name?: string }>, id: string): string {
  const user = users.get(id);
  if (!user || user.name === undefined) {
    return "";
  }
  return user.name !== "" ? user.name : "anonymous";
}
