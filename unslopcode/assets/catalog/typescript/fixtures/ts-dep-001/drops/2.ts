// chalk is an optional peer dependency
try {
  const chalk = await import("chalk");
} catch {
  console.warn("no colors");
}
