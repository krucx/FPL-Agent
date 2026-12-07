import { useEffect, useState } from "react";
import { api } from "../api";

type Schedule = { checked_gameweek: number | null; missed_gameweek: number | null };

export function useSchedule() {
  const [schedule, setSchedule] = useState<Schedule | null>(null);
  useEffect(() => {
    let active = true;
    let timer: ReturnType<typeof setTimeout>;
    async function checkSchedule() {
      try {
        const status = await api<Schedule>("/schedule");
        if (active) setSchedule(status);
      } catch {
        // A schedule lookup failure leaves manual start available.
      }
      if (active) timer = setTimeout(checkSchedule, 5000);
    }
    void checkSchedule();
    return () => {
      active = false;
      clearTimeout(timer);
    };
  }, []);
  return schedule;
}
