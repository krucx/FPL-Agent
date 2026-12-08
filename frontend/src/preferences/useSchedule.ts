import { useQuery } from "../data/query";

type Schedule = { checked_gameweek: number | null; missed_gameweek: number | null };

// A schedule lookup failure leaves manual start available.
export function useSchedule() {
  return useQuery<Schedule>("/schedule", { poll: 5000 }).data ?? null;
}
