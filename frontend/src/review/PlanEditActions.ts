import type { Plan, Player } from "./types";

export type EditBody =
  | { lineup: { out: number; in: number } }
  | { transfer: { out: number; in: number } }
  | { captain: number }
  | { vice_captain: number }
  | { bench: number[] }
  | { undo: true }
  | { reset: true }
  | { chip: string | null; confirm_discard?: boolean };

export const lineupEdit = (out: Player, incoming: Player): EditBody => ({ lineup: { out: out.id, in: incoming.id } });
export const transferEdit = (out: Player, incoming: Player): EditBody => ({ transfer: { out: out.id, in: incoming.id } });

export function replacementEdit(out: Player, incoming: Player): EditBody {
  return transferEdit(out, incoming);
}

export type DropDecision = { legal: true } | { legal: false; reason: string };

const positionCode: Record<number, Player["position"]> = { 1: "GK", 2: "DEF", 3: "MID", 4: "FWD" };

export function lineupSwapDecision(plan: Plan, out: Player, incoming: Player): DropDecision {
  const outInXi = plan.xi.some((player) => player.id === out.id);
  const incomingInXi = plan.xi.some((player) => player.id === incoming.id);
  const outOnBench = plan.bench.some((player) => player.id === out.id);
  const incomingOnBench = plan.bench.some((player) => player.id === incoming.id);
  if (out.id === incoming.id) return { legal: false, reason: "Choose a different player to swap." };
  if (!((outInXi && incomingOnBench) || (outOnBench && incomingInXi))) {
    return { legal: false, reason: "Swap a player in the XI with a player on the bench." };
  }
  if (!plan.lineup_limits) return { legal: false, reason: "Lineup limits are not available for this Plan." };
  const xi = outInXi
    ? plan.xi.map((player) => player.id === out.id ? incoming : player)
    : plan.xi.map((player) => player.id === incoming.id ? out : player);
  if (xi.length !== plan.lineup_limits.size) {
    return { legal: false, reason: `The starting XI must contain ${plan.lineup_limits.size} players.` };
  }
  for (const [typeId, limits] of Object.entries(plan.lineup_limits.positions)) {
    const position = positionCode[Number(typeId)];
    if (!position) continue;
    const count = xi.filter((player) => player.position === position).length;
    if (count < limits.minimum || count > limits.maximum) {
      return { legal: false, reason: `${position} players in the XI must be between ${limits.minimum} and ${limits.maximum}; this swap would leave ${count}.` };
    }
  }
  return { legal: true };
}

export function captainDropDecision(plan: Plan, kind: "captain" | "vice_captain", target: Player): DropDecision {
  if (!plan.xi.some((player) => player.id === target.id)) {
    return { legal: false, reason: "Captain and vice-captain must be in the starting XI." };
  }
  if (kind === "captain" && plan.vice_captain.id === target.id) {
    return { legal: false, reason: "A player cannot be both captain and vice-captain." };
  }
  if (kind === "vice_captain" && plan.captain.id === target.id) {
    return { legal: false, reason: "A player cannot be both captain and vice-captain." };
  }
  return { legal: true };
}

export function benchReorderEdit(bench: Player[], out: Player, target: Player): EditBody {
  const ordered = [...bench];
  const from = ordered.findIndex((player) => player.id === out.id);
  const to = ordered.findIndex((player) => player.id === target.id);
  if (from >= 0 && to >= 0 && from !== to) [ordered[from], ordered[to]] = [ordered[to]!, ordered[from]!];
  return { bench: ordered.map((player) => player.id) };
}
