import { NavLink, Navigate, Route, Routes } from "react-router-dom";
import { PreferencesPage } from "./preferences/PreferencesPage";
import { ReviewPage } from "./review/ReviewPage";
import { RunHistory } from "./history/RunHistory";
import { SwipePage } from "./swipe/SwipePage";
import { RetrospectivePage } from "./retro/RetrospectivePage";

// App shell. Each screen lives in its own folder; add a <Route> and a nav link per screen.
export function App() {
  return (
    <>
      <header className="shell">
        <strong>FPL Agent</strong>
        <nav aria-label="Main">
          <NavLink to="/review">Review</NavLink>
          <NavLink to="/swipe">Shortlist</NavLink>
          <NavLink to="/preferences">Preferences</NavLink>
          <NavLink to="/history">Run history</NavLink>
          <NavLink to="/retrospective">Retrospective</NavLink>
        </nav>
      </header>
      <main>
        <Routes>
          <Route path="/" element={<Navigate to="/review" replace />} />
          <Route path="/review" element={<ReviewPage />} />
          <Route path="/swipe" element={<SwipePage />} />
          <Route path="/preferences" element={<PreferencesPage />} />
          <Route path="/history" element={<RunHistory />} />
          <Route path="/retrospective" element={<RetrospectivePage />} />
          <Route path="*" element={<p>Page not found.</p>} />
        </Routes>
      </main>
    </>
  );
}
