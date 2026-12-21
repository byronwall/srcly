// With strictNullChecks off no type holds null, so this guard's type reads
// "never nullish" although `name` may be undefined. `fileFacts` names no
// impossible defense in a project with no null proof.
export function label(name: string) {
  return name ?? "none";
}
