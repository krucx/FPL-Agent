import { NavLink, Navigate, Route, Routes } from "react-router-dom";
import { ReviewPage } from "./review/ReviewPage";

// App shell. Each screen lives in its own folder; add a <Route> and a nav link per screen.
export function App() {
  return (
    <>
      <header className="shell">
        <strong>FPL Agent</strong>
        <nav aria-label="Main">
          <NavLink to="/review">Review</NavLink>
        </nav>
      </header>
      <main>
        <Routes>
          <Route path="/" element={<Navigate to="/review" replace />} />
          <Route path="/review" element={<ReviewPage />} />
          <Route path="*" element={<p>Page not found.</p>} />
        </Routes>
      </main>
    </>
  );
}
