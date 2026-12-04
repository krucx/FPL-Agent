import { useState, type CSSProperties } from "react";
import { clubAccents } from "./clubs";

export function ComponentGallery() {
  const [tab, setTab] = useState("Buttons");
  const [toast, setToast] = useState(false);
  return <section className="gallery"><p className="eyebrow">FOUNDATION</p><h1>Component reference</h1><p>Theme tokens and accessible building blocks used throughout FPL Agent.</p>
    <section className="panel"><h2>Theme tokens</h2><div className="token-grid">{[["Background", "var(--background)"], ["Surface", "var(--surface)"], ["Foreground", "var(--foreground)"], ["Muted", "var(--muted)"], ["Primary", "var(--primary)"], ["Border", "var(--border)"], ["Radius", "var(--radius)"], ["Space", "var(--space-4)"]].map(([label, value]) => <div className="token" key={label}><span>{label}</span><code>{value}</code></div>)}</div></section>
    <section className="panel"><h2>Buttons and club accent</h2><button className="button-primary" onClick={() => setToast(true)}>Primary action</button> <button className="button-secondary" onClick={() => setToast(true)}>Secondary action</button> <span className="club-accent" style={{ "--club-accent": clubAccents.ARS } as CSSProperties}>ARS</span></section>
    <section className="panel"><h2>Dialog</h2><details><summary>Open example dialog</summary><div className="dialog-example" role="group" aria-label="Example dialog"><p>This inline example uses a native disclosure so keyboard and screen reader users can operate it.</p><button className="button-secondary" onClick={(event) => (event.currentTarget.closest("details")!.open = false)}>Close</button></div></details></section>
    <section className="panel"><h2>Accordion</h2><details><summary>What is a theme token?</summary><p>A named design value shared by every screen.</p></details></section>
    <section className="panel"><h2>Tabs</h2><div className="subnav" role="tablist" aria-label="Example tabs">{["Buttons", "Cards"].map((name) => <button key={name} role="tab" aria-selected={tab === name} onClick={() => setTab(name)}>{name}</button>)}</div><p>{tab} example content</p></section>
    <section className="panel"><h2>Toast</h2><button className="button-secondary" onClick={() => { setToast(true); window.setTimeout(() => setToast(false), 4000); }}>Show toast</button>{toast && <p role="status" className="toast">Saved successfully.</p>}</section>
  </section>;
}
