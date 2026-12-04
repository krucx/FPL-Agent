import { NavLink, Navigate, Route, Routes, useLocation } from "react-router-dom";
import { useEffect, useState } from "react";
import { PreferencesPage } from "./preferences/PreferencesPage";
import { RunPage } from "./preferences/RunPage";
import { ReviewPage } from "./review/ReviewPage";
import { RunHistory } from "./history/RunHistory";
import { RetrospectivePage } from "./retro/RetrospectivePage";
import { ComponentGallery } from "./ui/ComponentGallery";
import { SwipePage } from "./swipe/SwipePage";

type Theme = "light" | "dark" | "system";
function useTheme() {
  const [theme, setTheme] = useState<Theme>(() => (globalThis.localStorage?.getItem("fpl-theme") as Theme) || "system");
  useEffect(() => {
    const sync = () => setTheme((globalThis.localStorage?.getItem("fpl-theme") as Theme) || "system");
    window.addEventListener("fpl-theme-change", sync);
    return () => window.removeEventListener("fpl-theme-change", sync);
  }, []);
  useEffect(() => {
    document.documentElement.dataset.theme = theme;
    globalThis.localStorage?.setItem("fpl-theme", theme);
  }, [theme]);
  return [theme, setTheme] as const;
}

function HistoryArea() {
  const location = useLocation();
  const retrospective = location.pathname === "/retrospective";
  return <><div className="subnav" role="tablist" aria-label="History views">
    <NavLink role="tab" aria-selected={!retrospective} to="/history">Run history</NavLink>
    <NavLink role="tab" aria-selected={retrospective} to="/retrospective">Retrospective</NavLink>
  </div>{retrospective ? <RetrospectivePage /> : <RunHistory />}</>;
}

export function App() {
  const [theme, setTheme] = useTheme();
  return <div className="app-shell">
    <header className="topbar"><a className="brand" href="/"><span className="brand-mark" aria-hidden="true">F</span><span>FPL Agent</span></a>
      <nav className="primary-nav" aria-label="Main navigation">
        <NavLink end to="/">This Gameweek</NavLink><NavLink to="/history">History</NavLink><NavLink to="/settings">Settings</NavLink>
      </nav>
      <label className="theme-control">Theme <select aria-label="Theme" value={theme} onChange={(event) => setTheme(event.target.value as Theme)}><option value="system">System</option><option value="light">Light</option><option value="dark">Dark</option></select></label>
    </header>
    <main className="page-content"><Routes>
      <Route path="/" element={<ReviewPage />} /><Route path="/review" element={<Navigate to="/" replace />} /><Route path="/swipe" element={<SwipePage />} />
      <Route path="/history" element={<HistoryArea />} /><Route path="/retrospective" element={<HistoryArea />} />
      <Route path="/settings/*" element={<PreferencesPage />} /><Route path="/preferences" element={<Navigate to="/settings/strategy" replace />} /><Route path="/run" element={<RunPage />} />
      <Route path="/components" element={<ComponentGallery />} /><Route path="*" element={<p>Page not found.</p>} />
    </Routes></main>
    <footer className="shell-footer"><NavLink to="/components">UI components</NavLink></footer>
  </div>;
}
