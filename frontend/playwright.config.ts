import { defineConfig } from "@playwright/test";

const PORT = Number(process.env.FPL_E2E_PORT ?? 8765);
const DATA = "e2e/.data";

// Starts the real FastAPI app (serving the built page) on localhost with recorded-shape data.
export default defineConfig({
  testDir: "e2e",
  workers: 1,
  use: { baseURL: `http://127.0.0.1:${PORT}`, browserName: "chromium" },
  webServer: [{
    command:
      `rm -rf ${DATA} && mkdir -p ${DATA} && npm run build && ` +
      `cd ../backend && PYTHONPATH=tests uv run python tests/e2e_server.py ../frontend/${DATA} ../frontend/dist ${PORT}`,
    url: `http://127.0.0.1:${PORT}/api/review`,
    timeout: 120_000,
    reuseExistingServer: false,
  }, {
    // The prior Retrospective spec needs its own saved reports and finality data.
    command:
      `mkdir -p ${DATA}/prior && cd ../backend && ` +
      `PYTHONPATH=tests FPL_ODDS_API_KEY_FILE=../frontend/${DATA}/unused-key uv run python tests/e2e_server.py ../frontend/${DATA}/prior ../frontend/dist ${PORT + 1} --final-prior`,
    url: `http://127.0.0.1:${PORT + 1}/api/health`,
    timeout: 120_000,
    reuseExistingServer: false,
  }],
});
