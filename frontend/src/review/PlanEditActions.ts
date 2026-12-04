import type { Player } from "./types";

export type EditBody =
  | { lineup: { out: number; in: number } }
  | { transfer: { out: number; in: number } }
  | { captain: number }
  | { vice_captain: number }
  | { bench: number[] }
  | { undo: true }
  | { reset: true };

export const lineupEdit = (out: Player, incoming: Player): EditBody => ({ lineup: { out: out.id, in: incoming.id } });
export const transferEdit = (out: Player, incoming: Player): EditBody => ({ transfer: { out: out.id, in: incoming.id } });

export function replacementEdit(out: Player, incoming: Player): EditBody {
  return transferEdit(out, incoming);
}
