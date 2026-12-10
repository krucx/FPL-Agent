import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { resetQueries, useQuery } from "../data/query";
import LessonCards from "./LessonCards";
import type { Lesson, LessonListing } from "./lessons";

const lesson = (id: string, club: string, positions: number[], factor: number): Lesson => ({
  id, team: 1, club, positions, factor, evidence_gws: 4, projected: 138.3, actual: 91, expires_gw: 20, enabled: true, note: "",
});
const player = (id: number, web_name: string, club_name: string, position: string) => ({ id, web_name, club_name, position });

let listing: LessonListing;
let run: Record<string, unknown>;
let refuse: boolean;

beforeEach(() => {
  resetQueries();
  refuse = false;
  run = { run_id: "r", pre_run_team: { player_ids: [1, 2] }, plan: null };
  listing = {
    lessons_enabled: true, lessons_gameweek: 14,
    lessons: [lesson("spurs", "Spurs", [4], -0.15), lesson("arsenal", "Arsenal", [1, 2], -0.15), lesson("liverpool", "Liverpool", [3], 0.1)],
  };
  vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
    if (url === "/api/retrospectives") return Response.json(listing);
    if (url === "/api/runs/latest") return Response.json(run);
    if (url === "/api/players") return Response.json({ players: [
      player(1, "Raya", "Arsenal", "Goalkeeper"), player(2, "Saka", "Arsenal", "Midfielder"), player(3, "Wirtz", "Liverpool", "Midfielder"),
    ] });
    const id = url.split("/").pop();
    if (init?.method === "PUT") {
      if (refuse) return Response.json({ detail: "unknown Lesson" }, { status: 404 });
      listing = { ...listing, lessons: listing.lessons.map((x) => x.id === id ? { ...x, ...JSON.parse(String(init.body)) } : x) };
      return Response.json(listing.lessons.find((x) => x.id === id));
    }
    return Response.json({ detail: "missing" }, { status: 404 });
  }));
});

afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

function Page({ gameweek }: { gameweek: number }) {
  const saved = useQuery<LessonListing>("/retrospectives");
  return saved.data ? <LessonCards gameweek={gameweek} listing={saved.data} onStale={() => void saved.refresh()} /> : null;
}
const open = (gameweek = 14) => render(<Page gameweek={gameweek} />, { wrapper: MemoryRouter });
const headings = (group: string) => within(screen.getByRole("region", { name: group })).getAllByRole("heading", { level: 4 }).map((x) => x.textContent);

test("groups cards by what to do, with the owner's players first", async () => {
  open();
  const arsenal = await screen.findByRole("article", { name: "Avoid Arsenal goalkeepers and defenders" });
  expect(await within(arsenal).findByText("Raya")).toBeTruthy();
  expect(arsenal.textContent).not.toContain("Saka");
  expect(headings("Favour")).toEqual(["Back Liverpool midfielders"]);
  expect(headings("Avoid")).toEqual(["Avoid Arsenal goalkeepers and defenders", "Avoid Spurs forwards"]);
  expect(arsenal.textContent).toContain("Below projection in 4 of the last 5 Gameweeks: 91 points against 138.3 projected.");
  expect(arsenal.textContent).toContain("Used in your projections: lowers them by 15%.");
  expect(screen.getByText(/from the next Run, not a Plan already made/)).toBeTruthy();
  expect(screen.queryByRole("switch")).toBeNull();
});

test("a Plan that FPL has replaces the squad the Run started from", async () => {
  run = { ...run, plan: { starting_xi: [3], bench: [2] }, apply_outcome: { phase: "verified" } };
  open();
  const liverpool = await screen.findByRole("article", { name: "Back Liverpool midfielders" });
  expect(await within(liverpool).findByText("Wirtz")).toBeTruthy();
  expect(screen.queryByText("Raya")).toBeNull();
});

test("an ignored Lesson moves to Ignored, and Undo and Use bring it back", async () => {
  open();
  const name = "Avoid Spurs forwards";
  fireEvent.click(await screen.findByRole("button", { name: `Ignore this Lesson: ${name}` }));
  const undo = await screen.findByRole("button", { name: "Undo" });
  await waitFor(() => expect(document.activeElement).toBe(undo));
  expect(screen.getByRole("status").textContent).toContain(`Ignoring “${name}” from the next Run.`);
  expect(headings("Avoid")).toEqual(["Avoid Arsenal goalkeepers and defenders"]);
  const ignored = screen.getByText("Ignored (1)").closest("details")!;
  expect(ignored.open).toBe(false);
  expect(ignored.textContent).toContain(name);

  fireEvent.click(undo);
  const again = await screen.findByRole("button", { name: `Ignore this Lesson: ${name}` });
  await waitFor(() => expect(document.activeElement).toBe(again));
  expect(screen.queryByText("Ignored (1)")).toBeNull();

  fireEvent.click(again);
  fireEvent.click(await screen.findByText("Ignored (1)"));
  fireEvent.click(await screen.findByRole("button", { name: `Use this Lesson: ${name}` }));
  expect(await screen.findByText(`Using “${name}” from the next Run.`)).toBeTruthy();
  expect(listing.lessons.every((x) => x.enabled)).toBe(true);
});

test("a choice the server refuses changes nothing and reloads the set", async () => {
  open();
  const button = await screen.findByRole("button", { name: /^Ignore this Lesson: Avoid Spurs/ });
  refuse = true;
  listing = { ...listing, lessons: listing.lessons.slice(1) };
  fireEvent.click(button);
  expect((await screen.findByRole("alert")).textContent).toContain("Not saved");
  await waitFor(() => expect(screen.queryByRole("article", { name: "Avoid Spurs forwards" })).toBeNull());
});

test("says no Lesson is used when all are ignored, and no card looks active", async () => {
  listing = { ...listing, lessons_enabled: false };
  open();
  expect(await screen.findByText("No Lesson is being used.")).toBeTruthy();
  expect(screen.queryByText("Used in your projections")).toBeNull();
  expect(screen.getAllByRole("article").every((x) => x.classList.contains("is-unused"))).toBe(true);
  expect(screen.queryByRole("button", { name: /this Lesson/ })).toBeNull();
  expect(screen.getByRole("link", { name: "Use Lessons again in Settings" }).getAttribute("href")).toBe("/settings/ai");
});

test("an earlier Gameweek links to the current set instead of listing Lessons", async () => {
  open(12);
  const link = await screen.findByRole("link", { name: "See the current Lessons in Gameweek 14" });
  expect(link.getAttribute("href")).toBe("/?gw=14&stage=retrospective");
  expect(screen.queryByRole("article")).toBeNull();
});

test("says so when no trend is strong enough", async () => {
  listing = { ...listing, lessons: [] };
  open();
  expect(await screen.findByText("No club trend is strong enough for a Lesson now.")).toBeTruthy();
});
