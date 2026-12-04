// Shapes of the `chips` section of GET /api/review (see backend fpl_agent.chips).
export interface ChipSlot {
  name: string;
  label: string;
  start: number;
  stop: number;
  number: number;
  remaining: number;
  status: "used" | "available" | "upcoming" | "expired";
  used_event: number | null;
  icon_key: string;
  supported: boolean;
}

export interface ChipAdvice {
  name: string;
  label: string;
  action: "play" | "hold" | "unsupported";
  gameweek: number;
  reason: string;
  value: number | null;
  window_start: number;
  window_stop: number;
}

export interface ChipReport {
  slots: ChipSlot[];
  advice: ChipAdvice[];
  recommended: ChipAdvice | null;
  warnings: string[];
}

export const noChips: ChipReport = { slots: [], advice: [], recommended: null, warnings: [] };
