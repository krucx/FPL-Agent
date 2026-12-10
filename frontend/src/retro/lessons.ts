export type Lesson = {
  id: string;
  team: number;
  club: string;
  positions: number[];
  factor: number;
  evidence_gws: number;
  projected: number;
  actual: number;
  expires_gw: number;
  enabled: boolean;
  note: string;
};

// `lessons_gameweek` is the final Gameweek the set was built from; each new one replaces it.
export type LessonListing = { lessons: Lesson[]; lessons_enabled?: boolean; lessons_gameweek?: number | null };
