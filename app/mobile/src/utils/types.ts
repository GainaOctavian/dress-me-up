import { SubcategoryInfo } from "../types/layering";

const MAX_RESULTS = 24;

// Types whose name, other names or family match every word typed, best first:
// another name of a whole family ("tee" -> T-shirt), then labels starting with
// it, then a word of the label, then the rest.
export function searchTypes(types: Record<string, SubcategoryInfo>, query: string): string[] {
  const words = query.toLowerCase().split(/[\s-]+/).filter(Boolean);
  if (!words.length) return [];
  const rank = (key: string): number | null => {
    const t = types[key];
    const label = t.label.toLowerCase().replace(/-/g, " ");
    const parts = label.split(" ");
    const all = `${label} ${key.replace(/_/g, " ")} ${t.words} ${types[t.family]?.label ?? ""}`
      .toLowerCase().split(/[\s-]+/);
    if (!words.every((w) => all.some((x) => x.startsWith(w)))) return null;
    if (t.family === key && words.every((w) => t.words.split(/[\s-]+/).includes(w))) return 0;
    if (label.startsWith(words.join(" "))) return 1;
    return words.every((w) => parts.some((x) => x.startsWith(w))) ? 2 : 3;
  };
  return Object.keys(types)
    .map((key, i) => ({ key, i, r: rank(key) }))
    .filter((x) => x.r !== null)
    .sort((a, b) => a.r! - b.r! || a.i - b.i)
    .slice(0, MAX_RESULTS)
    .map((x) => x.key);
}
