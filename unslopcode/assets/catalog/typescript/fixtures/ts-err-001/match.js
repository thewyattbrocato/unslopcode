export function save(write) {
  try {
    write();
  } catch (error) {} // HIT
}
