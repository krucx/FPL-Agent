import { useRef, type ReactNode } from "react";
import { NavLink, Navigate, Route, Routes } from "react-router-dom";
import { PreferencesPage } from "./preferences/PreferencesPage";
import { WorkflowPage } from "./workflow/WorkflowPage";
import { WorkflowNotifications } from "./workflow/WorkflowNotifications";
import { ComponentGallery } from "./ui/ComponentGallery";
import { ThemeProvider, useThemeSetting, type Theme } from "./theme";
import { usePageTiming } from "./pageTiming";
import { UpdatingMarker } from "./ui/UpdatingMarker";

export function App() {
  return <ThemeProvider><AppShell /></ThemeProvider>;
}

function AppShell() {
  const { theme, setTheme, error } = useThemeSetting();
  const main = useRef<HTMLElement>(null);
  return <div className="app-shell">
    <header className="topbar"><a className="brand" href="/"><span className="brand-mark" aria-hidden="true">F</span><span>FPL Agent</span></a>
      <nav className="primary-nav" aria-label="Main navigation">
        <NavLink end to="/">Workflow</NavLink><NavLink to="/settings">Settings</NavLink>
      </nav>
      <label className="theme-control">Theme <select aria-label="Theme" value={theme} onChange={(event) => setTheme(event.target.value as Theme)}><option value="system">System</option><option value="light">Light</option><option value="dark">Dark</option></select></label>
      <WorkflowNotifications onFollow={() => main.current?.focus()} />
    </header>
    {error && <p className="inline-error theme-error" role="alert">{error}</p>}
    <main className="page-content" ref={main} tabIndex={-1}><Routes>
      <Route path="/" element={<WorkflowPage />} /><Route path="/review" element={<Navigate to="/" replace />} />
      <Route path="/swipe" element={<Navigate to="/?stage=swipes" replace />} /><Route path="/run" element={<Navigate to="/?stage=data" replace />} />
      <Route path="/history" element={<Navigate to="/?stage=data" replace />} /><Route path="/retrospective" element={<Navigate to="/?stage=retrospective" replace />} />
      <Route path="/settings/*" element={<PreferencesPage />} /><Route path="/preferences" element={<Navigate to="/settings/strategy" replace />} />
      <Route path="/components" element={<StaticPage page="components"><ComponentGallery /></StaticPage>} />
      <Route path="*" element={<StaticPage page="not-found"><p>Page not found.</p></StaticPage>} />
    </Routes></main>
    <UpdatingMarker />
  </div>;
}

function StaticPage({ page, children }: { page: "components" | "not-found"; children: ReactNode }) {
  usePageTiming(page, true);
  return children;
}
