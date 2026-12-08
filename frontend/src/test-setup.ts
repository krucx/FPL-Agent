import { cleanup } from "@testing-library/react";
import { afterEach } from "vitest";
import { resetQueries } from "./data/query";

afterEach(() => {
  cleanup();
  resetQueries();
});
