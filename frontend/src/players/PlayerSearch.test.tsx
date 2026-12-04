import { fireEvent, render, screen } from "@testing-library/react";
import { expect, test, vi } from "vitest";
import { Avatar, PlayerSearch } from "./PlayerSearch";
import type { Player } from "./search";

const players: Player[] = [
  { id: 1, web_name: "Saka", full_name: "Bukayo Saka", club_name: "Arsenal", club_code: "ARS", position: "Midfielder", price: 10.0, availability: "Available", photo_url: null, badge_url: null },
  { id: 2, web_name: "Saliba", full_name: "William Saliba", club_name: "Arsenal", club_code: "ARS", position: "Defender", price: 6.0, availability: "Available", photo_url: null, badge_url: null },
];

test("shows initials when a photo request fails without changing the failed URL", () => {
  const player = { ...players[0], photo_url: "/assets/players/123.png" };
  const { container } = render(<Avatar player={player} />);
  const image = container.querySelector("img:not(.player-badge)") as HTMLImageElement;

  expect(image.hidden).toBe(false);
  fireEvent.error(image);
  expect(image.hidden).toBe(true);
  expect(image.getAttribute("src")).toBe("/assets/players/123.png");
  expect(container.querySelector("span[aria-hidden='true']")?.textContent).toBe("BS");
});

test("closes with Escape and restores input focus while retaining search and filters", () => {
  render(<><PlayerSearch label="Swap out" players={players} onSelect={vi.fn()} mineIds={[1]} /><button>Outside</button></>);
  const input = screen.getByRole("combobox", { name: "Swap out" });
  fireEvent.focus(input);
  fireEvent.change(input, { target: { value: "Saka" } });
  fireEvent.click(screen.getByRole("checkbox", { name: "Mine" }));
  expect(screen.getByText("1 player available")).toBeTruthy();
  fireEvent.keyDown(screen.getByRole("checkbox", { name: "Mine" }), { key: "Escape" });
  expect(screen.queryByRole("listbox")).toBeNull();
  expect(document.activeElement).toBe(input);
  expect((input as HTMLInputElement).value).toBe("Saka");
  fireEvent.focus(input);
  expect((screen.getByRole("checkbox", { name: "Mine" }) as HTMLInputElement).checked).toBe(true);
});

test("closes by outside pointer, focus leaving, visible Close, and selection", () => {
  const onSelect = vi.fn();
  render(<><PlayerSearch label="Swap out" players={players} onSelect={onSelect} /><button>Outside</button></>);
  const input = screen.getByRole("combobox", { name: "Swap out" });
  fireEvent.focus(input);
  expect(screen.getByRole("button", { name: "Close search" })).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "Close search" }));
  expect(screen.queryByRole("listbox")).toBeNull();
  expect(document.activeElement).toBe(input);
  fireEvent.focus(input);
  fireEvent.blur(input, { relatedTarget: screen.getByRole("button", { name: "Outside" }) });
  expect(screen.queryByRole("listbox")).toBeNull();
  fireEvent.focus(input);
  fireEvent.pointerDown(screen.getByRole("button", { name: "Outside" }));
  expect(screen.queryByRole("listbox")).toBeNull();
  fireEvent.focus(input);
  fireEvent.click(screen.getByRole("option", { name: /Saka/ }));
  expect(onSelect).toHaveBeenCalledWith(players[0]);
  expect(screen.queryByRole("listbox")).toBeNull();
});
