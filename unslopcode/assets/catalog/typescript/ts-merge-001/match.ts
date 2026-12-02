// Conflicts a merge left in the file. The check reports each block at its opening line.
export function total(items: number[]): number {
<<<<<<< HEAD // HIT
  return items.reduce((sum, item) => sum + item, 0);
=======
  let sum = 0;
  for (const item of items) sum += item;
  return sum;
>>>>>>> feature/loop
}

export const LIMIT =
<<<<<<< ours // HIT
  10;
||||||| base
  5;
=======
  20;
>>>>>>> theirs

export const NAME = "shop";
