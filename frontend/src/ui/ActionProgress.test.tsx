import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { api, ApiError } from "../api";
import { ActionProgress, BusyButton } from "./ActionProgress";
import { useServerAction, type ServerAction } from "./useServerAction";

const action = (patch: Partial<ServerAction> = {}): ServerAction => ({
  kind: "approve", title: "Approving the Plan", status: "running", step: "Reading FPL's latest prices and fixtures…",
  completed: [], percent: 0, message: null, ...patch,
});

let reading: ServerAction | null;
let release: (reply: Response) => void;

beforeEach(() => {
  reading = null;
  vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
    if (url === "/api/actions/approve") return reading ? Response.json(reading) : Response.json({ detail: "none" }, { status: 404 });
    if (url === "/api/plans/p/approve" && init?.method === "POST") return new Promise<Response>((resolve) => { release = resolve; });
    throw new Error(`unexpected ${url}`);
  }));
});
afterEach(() => vi.unstubAllGlobals());

function Approve({ onFollowedEnd }: { onFollowedEnd?: () => void }) {
  const action = useServerAction("approve", { title: "Approving the Plan", firstStep: "Starting…", onFollowedEnd });
  const confirm = () => action.run(() => api("/plans/p/approve", { method: "POST" }), {
    success: "Approved.",
    failure: (error) => error instanceof ApiError && error.status === 409 ? "This Plan no longer fits FPL's latest data." : "Approval failed.",
  }).catch(() => undefined);
  return <>
    <BusyButton className="button-primary" busy={action.busy} busyLabel="Approving…" onClick={() => void confirm()}>Confirm approval</BusyButton>
    {action.view && <ActionProgress {...action.view} completedNoun="step" />}
  </>;
}

test("a working button cannot be pressed twice and says it is working", () => {
  render(<BusyButton className="button-primary" busy busyLabel="Approving…" onClick={() => undefined}>Confirm approval</BusyButton>);
  const button = screen.getByRole("button", { name: "Approving…" });
  expect(button.hasAttribute("disabled")).toBe(true);
  expect(button.getAttribute("aria-busy")).toBe("true");
});

test("shows the backend's real steps while the request works, then success at 100%", async () => {
  render(<Approve />);
  await userEvent.click(screen.getByRole("button", { name: "Confirm approval" }));

  const card = screen.getByRole("region", { name: "Approving the Plan" });
  expect(screen.getByRole("button", { name: "Approving…" }).hasAttribute("disabled")).toBe(true);
  expect(within(card).getByText("Starting…")).toBeTruthy();
  reading = action({ step: "Checking your team against FPL…", completed: ["Reading FPL's latest prices and fixtures…"], percent: 25 });
  await waitFor(() => expect(within(card).getByText("Checking your team against FPL…")).toBeTruthy());
  expect(within(card).getByRole("progressbar").hasAttribute("aria-valuenow")).toBe(false); // no guessed percentage
  expect(within(card).getByRole("progressbar").getAttribute("aria-valuetext")).toBe("Checking your team against FPL…");
  expect(within(card).getByText("1 completed step")).toBeTruthy();

  release(Response.json({ phase: "approved" }));
  await waitFor(() => expect(within(card).getByText("Approved.")).toBeTruthy());
  expect(within(card).getByRole("progressbar").getAttribute("aria-valuenow")).toBe("100");
  expect(card.className).toContain("is-succeeded");
  expect(within(card).getByText("2 completed steps")).toBeTruthy();
  expect(screen.getByRole("button", { name: "Confirm approval" }).hasAttribute("disabled")).toBe(false);
});

test("an error ends the progress with what went wrong and frees the button", async () => {
  render(<Approve />);
  await userEvent.click(screen.getByRole("button", { name: "Confirm approval" }));
  reading = action({ step: "Checking your team against FPL…", completed: ["Reading FPL's latest prices and fixtures…"], percent: 25 });
  const card = screen.getByRole("region", { name: "Approving the Plan" });
  await waitFor(() => expect(within(card).getByText("Checking your team against FPL…")).toBeTruthy());

  release(Response.json({ detail: { reasons: ["price changed"] } }, { status: 409 }));
  await waitFor(() => expect(within(card).getByText("This Plan no longer fits FPL's latest data.")).toBeTruthy());
  expect(card.className).toContain("is-failed");
  expect(within(card).queryByRole("progressbar")).toBeNull();
  expect(screen.getByRole("button", { name: "Confirm approval" }).hasAttribute("disabled")).toBe(false);
});

test("coming back to the page while the work runs shows the same progress until it ends", async () => {
  reading = action({ step: "Saving the approved Plan…", completed: ["a", "b", "c"], percent: 75 });
  const ended = vi.fn();
  render(<Approve onFollowedEnd={ended} />);

  const card = await screen.findByRole("region", { name: "Approving the Plan" });
  expect(within(card).getByText("Saving the approved Plan…")).toBeTruthy();
  expect(screen.getByRole("button", { name: "Approving…" }).hasAttribute("disabled")).toBe(true);
  reading = action({ status: "succeeded", step: "Saving the approved Plan…", completed: ["a", "b", "c", "Saving the approved Plan…"], percent: 100 });
  await waitFor(() => expect(ended).toHaveBeenCalledTimes(1));
  expect(card.className).toContain("is-succeeded");
  expect(screen.getByRole("button", { name: "Confirm approval" }).hasAttribute("disabled")).toBe(false);
});

test("an action that ended before the page opened is not shown again", async () => {
  reading = action({ status: "succeeded", percent: 100 });
  render(<Approve />);
  await new Promise((resolve) => setTimeout(resolve, 50));
  expect(screen.queryByRole("region")).toBeNull();
});
