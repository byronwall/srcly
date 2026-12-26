export async function load() {
  const { default: Legacy } = await import("./legacy");
  return shown(new Legacy());
}

function shown<T>(made: T): T {
  return made;
}
