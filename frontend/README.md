# Frontend UI foundation

Design values live in `src/shell.css` as CSS custom properties and are exposed to Tailwind through `tailwind.config.js`. Add screen colors through these semantic tokens, not literal color values. Club accents live in `src/ui/clubs.ts`; use them for decorative rings/edges only, with theme foreground tokens for text (several club shades do not meet AA as text).

The `/components` route is an unlinked living reference for tokens, buttons, dialog/disclosure, accordion, tabs, toast and a club accent, retained for its screenshot job. Theme selection supports System (the default, follows the OS), Light and Dark and persists as `fpl-theme` in local storage.

For UI Playwright specs, import `expectNoSeriousA11yIssues` from `e2e/accessibility.ts`. It runs axe with WCAG 2.2 AA tags and fails on serious or critical violations. Keep keyboard checks alongside scans for new interactions.
