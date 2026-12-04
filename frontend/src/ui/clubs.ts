/** Accent swatches are decorative only; text always uses the theme foreground token. */
export const clubAccents = {
  ARS: "#EF0107", AVL: "#670E36", BOU: "#DA291C", BRE: "#E30613", BHA: "#0057B8",
  CHE: "#034694", CRY: "#1B458F", EVE: "#003399", FUL: "#CC0000", IPS: "#005BAC",
  LEI: "#003090", LIV: "#C8102E", MCI: "#6CABDD", MUN: "#DA291C", NEW: "#241F20",
  NFO: "#DD0000", SOU: "#D71920", TOT: "#132257", WHU: "#7A263A", WOL: "#FDB913",
} as const;

export type ClubCode = keyof typeof clubAccents;
