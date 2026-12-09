export type Lesson = {
  id: string;
  team: number;
  position: number;
  factor: number;
  evidence_gws: number;
  expires_gw: number;
  enabled: boolean;
  note: string;
};

export type LessonListing = { lessons: Lesson[]; lessons_enabled?: boolean };
