export const money = (tenths: number): string => `${tenths < 0 ? "−" : ""}£${(Math.abs(tenths) / 10).toFixed(1)}m`;
export const pts = (n: number): string => n.toFixed(1);
export const signed = (n: number): string => `${n >= 0 ? "+" : "−"}${Math.abs(n).toFixed(1)}`;

export function availability(p: { status: string; chance: number | null }): string | null {
  if (p.status === "a" && (p.chance === null || p.chance === 100)) return null;
  const label: Record<string, string> = {
    d: "Doubtful",
    i: "Injured",
    s: "Suspended",
    u: "Unavailable",
    n: "Not in squad",
  };
  const name = label[p.status] ?? "Check";
  return p.chance === null ? name : `${name} ${p.chance}%`;
}
