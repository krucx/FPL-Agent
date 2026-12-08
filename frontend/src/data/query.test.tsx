import { act, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { afterMutation, fetchFresh, invalidate, resetQueries, setQueryData, useQuery } from "./query";

function deferred<T>() {
  let resolve!: (value: T) => void;
  const promise = new Promise<T>((r) => { resolve = r; });
  return { promise, resolve };
}

function respond(body: unknown, status = 200) {
  return Promise.resolve(new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } }));
}

function Value({ path }: { path: string }) {
  const { data, error, updating } = useQuery<{ n: number }>(path);
  return <div>
    <span data-testid="value">{data ? String(data.n) : error ? `error ${error.message}` : "none"}</span>
    <span data-testid="updating">{updating ? "yes" : "no"}</span>
  </div>;
}

afterEach(() => { resetQueries(); vi.unstubAllGlobals(); });

describe("the shared client data layer", () => {
  it("renders a revisit from the cache at once and swaps in the newer answer", async () => {
    const second = deferred<Response>();
    const fetch = vi.fn()
      .mockImplementationOnce(() => respond({ n: 1 }))
      .mockImplementationOnce(() => second.promise);
    vi.stubGlobal("fetch", fetch);

    const first = render(<Value path="/thing" />);
    await waitFor(() => expect(screen.getByTestId("value").textContent).toBe("1"));
    first.unmount();

    render(<Value path="/thing" />);
    // The saved copy shows immediately while the quiet refresh runs.
    expect(screen.getByTestId("value").textContent).toBe("1");
    expect(screen.getByTestId("updating").textContent).toBe("yes");
    await act(async () => { second.resolve(await respond({ n: 2 })); });
    await waitFor(() => expect(screen.getByTestId("value").textContent).toBe("2"));
    expect(screen.getByTestId("updating").textContent).toBe("no");
    expect(fetch).toHaveBeenCalledTimes(2);
  });

  it("shares one request between screens reading the same data", async () => {
    const fetch = vi.fn(() => respond({ n: 3 }));
    vi.stubGlobal("fetch", fetch);
    render(<><Value path="/shared" /><Value path="/shared" /></>);
    await waitFor(() => expect(screen.getAllByTestId("value").map((node) => node.textContent)).toEqual(["3", "3"]));
    expect(fetch).toHaveBeenCalledTimes(1);
  });

  it("keeps the saved copy when a refresh fails", async () => {
    vi.stubGlobal("fetch", vi.fn()
      .mockImplementationOnce(() => respond({ n: 4 }))
      .mockImplementationOnce(() => respond({ detail: "down" }, 500)));
    const first = render(<Value path="/kept" />);
    await waitFor(() => expect(screen.getByTestId("value").textContent).toBe("4"));
    first.unmount();
    render(<Value path="/kept" />);
    await waitFor(() => expect(screen.getByTestId("updating").textContent).toBe("no"));
    expect(screen.getByTestId("value").textContent).toBe("4");
  });

  it("ignores a refresh that started before a mutation wrote newer data", async () => {
    const slow = deferred<Response>();
    vi.stubGlobal("fetch", vi.fn()
      .mockImplementationOnce(() => respond({ n: 1 }))
      .mockImplementationOnce(() => slow.promise));
    const first = render(<Value path="/raced" />);
    await waitFor(() => expect(screen.getByTestId("value").textContent).toBe("1"));
    first.unmount();
    render(<Value path="/raced" />);
    act(() => setQueryData("/raced", { n: 9 }));
    await act(async () => { slow.resolve(await respond({ n: 5 })); });
    expect(screen.getByTestId("value").textContent).toBe("9");
  });

  it("refetches only the data a mutation affects", async () => {
    const fetch = vi.fn((path: string) => respond({ n: path.length }));
    vi.stubGlobal("fetch", fetch);
    render(<><Value path="/runs/latest" /><Value path="/runs?limit=500" /><Value path="/settings" /></>);
    await waitFor(() => expect(fetch).toHaveBeenCalledTimes(3));
    await act(async () => { await invalidate(["/runs*"]); });
    const paths = fetch.mock.calls.slice(3).map(([path]) => path).sort();
    expect(paths).toEqual(["/api/runs/latest", "/api/runs?limit=500"]);
  });

  it("re-reads the server before an action, even with a fresh copy", async () => {
    const fetch = vi.fn()
      .mockImplementationOnce(() => respond({ n: 1 }))
      .mockImplementationOnce(() => respond({ n: 2 }));
    vi.stubGlobal("fetch", fetch);
    render(<Value path="/fresh" />);
    await waitFor(() => expect(screen.getByTestId("value").textContent).toBe("1"));
    let read: { n: number } | undefined;
    await act(async () => { read = await fetchFresh<{ n: number }>("/fresh"); });
    expect(read).toEqual({ n: 2 });
    expect(screen.getByTestId("value").textContent).toBe("2");
  });
});

describe("what each mutation invalidates", () => {
  async function refetchedAfter(mutation: Parameters<typeof afterMutation>[0]) {
    const fetch = vi.fn((path: string) => respond({ n: path.length }));
    vi.stubGlobal("fetch", fetch);
    const paths = ["/runs/latest", "/runs/abc", "/review", "/apply", "/preferences", "/preferences/options", "/settings", "/retrospectives"];
    render(<>{paths.map((path) => <Value key={path} path={path} />)}</>);
    await waitFor(() => expect(fetch).toHaveBeenCalledTimes(paths.length));
    await act(async () => { await afterMutation(mutation); });
    return fetch.mock.calls.slice(paths.length).map(([path]) => path.replace("/api", "")).sort();
  }

  it("a swipe refreshes the Run but not the Plan or Settings", async () => {
    expect(await refetchedAfter("swipes")).toEqual(["/runs/abc", "/runs/latest"]);
  });

  it("Continue refreshes the Run and the Plan", async () => {
    expect(await refetchedAfter("continue")).toEqual(["/review", "/runs/abc", "/runs/latest"]);
  });

  it("Approve and Apply refresh the Run but keep the Plan; their answer is the Apply state", async () => {
    expect(await refetchedAfter("approve")).toEqual(["/runs/abc", "/runs/latest"]);
    resetQueries();
    expect(await refetchedAfter("apply")).toEqual(["/runs/abc", "/runs/latest"]);
  });

  it("a Preferences save refreshes nothing else: they apply from the next Run", async () => {
    expect(await refetchedAfter("preferences")).toEqual([]);
  });

  it("a Settings save refreshes the Retrospective's Lessons switch", async () => {
    expect(await refetchedAfter("settings")).toEqual(["/retrospectives"]);
  });
});
