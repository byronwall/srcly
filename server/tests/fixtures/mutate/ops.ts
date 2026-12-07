// Every srcly mutate operator, once (tests/test_mutate.py lists the mutants it must give).
export function pick(a: number, b: number, flag: boolean, xs: number[]): number {
  if (a < 0) return -1;
  if (a >= b && flag) {
    return a;
  } else {
    xs.push(a);
  }
  while (b > a) b--;
  const c = flag || a === b ? 1 : 2;
  for (const x of xs) a += x;
  const d = xs[0] ?? 0;
  const inner = () => (a > 1 ? 1 : 0);
  return c + d + inner();
}

export const shout = (s: string) => (s.length > 3 ? s.toUpperCase() : s);

class Box {
  pick(n: number) {
    return n > 0;
  }
}
