/** @type {import('tailwindcss').Config} */
export default {
  darkMode: ["selector", '[data-theme="dark"]'],
  content: ["./index.html", "./src/**/*.{js,ts,jsx,tsx}"],
  theme: { extend: { colors: { background: "var(--background)", surface: "var(--surface)", foreground: "var(--foreground)", muted: "var(--muted)", border: "var(--border)", primary: "var(--primary)", accent: "var(--accent)" }, borderRadius: { theme: "var(--radius)" }, spacing: { 4: "var(--space-4)", 6: "var(--space-6)", 8: "var(--space-8)" } } },
  plugins: [],
};
