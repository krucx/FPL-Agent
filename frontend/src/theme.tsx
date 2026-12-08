import { createContext, useContext, useEffect, useMemo, useRef, useState } from "react";
import { api } from "./api";
import { fetchFresh, setQueryData, useQuery } from "./data/query";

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
  const saved = useQuery<AgentSettings>("/settings");
  const savedTheme = saved.data?.theme;
  useEffect(() => {
    if (savedTheme && !changed.current) setThemeState(savedTheme);
  }, [savedTheme]);
  useEffect(() => {
    if (saved.error && !saved.data) setError(`Could not load saved theme: ${saved.error.message}`);
  }, [saved.error, saved.data]);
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
        // Other settings may have changed elsewhere: save the theme onto the server's copy.
        const current = await fetchFresh<AgentSettings>("/settings");
        setQueryData("/settings", await api<AgentSettings>("/settings", { method: "PUT", body: { ...current, theme: value } }));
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
