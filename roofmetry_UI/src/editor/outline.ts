/** Plain functions that change a drawing. No React in here. */

/** The first free id: r1, r2, … or c1, c2, … */
export function newId(prefix: string, taken: Iterable<string>): string {
  const used = new Set(taken)
  for (let n = used.size + 1; ; n++) if (!used.has(prefix + n)) return prefix + n
}
