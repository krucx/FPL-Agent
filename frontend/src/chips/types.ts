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
  schedule?: ChipScheduleEntry[];
  verdict?: { action: "play now" | "hold" | "use it or lose it"; reason: string } | null;
}

export interface ChipScheduleEntry {
  name: string;
  label: string;
  gameweek: number;
  value: number | null;
  reason: string;
  provisional: boolean;
  use_it_or_lose_it: boolean;
  window_start: number;
  window_stop: number;
  moved_for_clash?: boolean;
}

export const noChips: ChipReport = { slots: [], advice: [], recommended: null, warnings: [] };
