import { createContext, useContext, useEffect, useMemo, useRef, useState } from "react";
import { api } from "./api";

export type Theme = "light" | "dark" | "system";
type AgentSettings = Record<string, unknown> & { theme: Theme };
type ThemeContextValue = { theme: Theme; setTheme: (theme: Theme) => void; error: string };
const ThemeContext = createContext<ThemeContextValue | null>(null);
const storedTheme = (): Theme => {
  const value = globalThis.localStorage?.getItem("fpl-theme");
  return value === "light" || value === "dark" || value === "system" ? value : "system";
};

export function ThemeProvider({ children }: { children: React.ReactNode }) {
  const [theme, setThemeState] = useState<Theme>(storedTheme);
  const [error, setError] = useState("");
  const changed = useRef(false);
  const saveQueue = useRef<Promise<void>>(Promise.resolve());
  const sequence = useRef(0);
  useEffect(() => {
    api<AgentSettings>("/settings").then((value) => {
      if (!changed.current) setThemeState(value.theme);
    }).catch((reason: Error) => setError(`Could not load saved theme: ${reason.message}`));
  }, []);
  useEffect(() => {
    document.documentElement.dataset.theme = theme;
    globalThis.localStorage?.setItem("fpl-theme", theme);
  }, [theme]);
  const setTheme = (value: Theme) => {
    const id = ++sequence.current;
    changed.current = true;
    setThemeState(value);
    setError("");
    saveQueue.current = saveQueue.current.then(async () => {
      try {
        const current = await api<AgentSettings>("/settings");
        await api<AgentSettings>("/settings", { method: "PUT", body: { ...current, theme: value } });
      } catch (reason) {
        if (sequence.current === id) setError(`Theme remains saved on this device but could not be saved to Settings: ${(reason as Error).message}`);
      }
    });
  };
  const context = useMemo(() => ({ theme, setTheme, error }), [theme, error]);
  return <ThemeContext.Provider value={context}>{children}</ThemeContext.Provider>;
}

export function useThemeSetting() {
  const value = useContext(ThemeContext);
  if (!value) throw new Error("useThemeSetting must be used within ThemeProvider");
  return value;
}
