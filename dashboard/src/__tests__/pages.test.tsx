import { render, screen, fireEvent, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import type { ReactNode } from "react";
import App from "../App";
import { Approvals, Rules } from "../pages/Rules";
import { Overview } from "../pages/Portfolio";

const fixtures: Record<string, unknown> = {
  "/api/v1/meta": { profile: "demo", demo: true, llm_provider: "fake" },
  "/api/v1/portfolio": {
    profile: "demo", as_of: "2020-04-30", nav: 12000, cash: 100, tbill: 1400, reserve_pct: 0.125, tech_pct: 0.1,
    positions: [{ ticker: "VOO", qty: 30, value: 10500, gain: 200, weight: 0.875, sector: "Index", cost: 10300, lots: 3 }],
    pending_approvals: 1,
  },
  "/api/v1/nav": [{ date: "2020-04-29", nav: 11900, flows: 0 }, { date: "2020-04-30", nav: 12000, flows: 0 }],
  "/api/v1/performance": { twr: 0.05, twr_ann: 0.1, mwr: 0.04, max_drawdown: -0.2, sharpe: 0.8 },
  "/api/v1/events?limit=25": [{ id: 1, date: "2020-04-30", rule_id: "R10", ticker: "AAPL", decision: "fire", reason: "stop loss" }],
  "/api/v1/reports/weekly/latest": { data: { upcoming_next_week: [{ type: "fomc_week", detail: "buys paused" }] } },
  "/api/v1/approvals": [{ id: 7, ticker: "VOO", side: "buy", notional: 100, qty: null, rule_id: "R01", intent_id: null,
    reason: "R01 monthly index buy", thesis: null, memo_id: null, fill_date: "2020-05-01", tranches: 3,
    trace: [{ rule_id: "R05", decision: "pass", reason: "reserve ok" }] }],
  "/api/v1/rules": { hash: "abc", markdown: "1. Put $100 into the index", rules: [{ id: "R01", name: "monthly_index_buy", kind: "scheduled", applies_to: "index", enabled: true, params: { amount: 100 } }] },
  "/api/v1/rules/changelog": { markdown: "| date | change |" },
};

const posts: string[] = [];

beforeEach(() => {
  posts.length = 0;
  vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
    if (init?.method === "POST") {
      posts.push(url);
      return new Response(JSON.stringify({ status: "applied" }), { status: 200 });
    }
    const body = fixtures[url];
    return body === undefined
      ? new Response("not found", { status: 404 })
      : new Response(JSON.stringify(body), { status: 200, headers: { "Content-Type": "application/json" } });
  }));
});

function wrap(ui: ReactNode) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(<QueryClientProvider client={qc}>{ui}</QueryClientProvider>);
}

test("overview shows NAV, TWR and the FOMC blackout", async () => {
  wrap(<Overview />);
  expect(await screen.findByText("$12,000")).toBeInTheDocument();
  expect(await screen.findByText("5.0%")).toBeInTheDocument();
  expect(await screen.findByText(/FOMC week/)).toBeInTheDocument();
  expect(screen.getByText("stop loss")).toBeInTheDocument();
});

test("approvals: keyboard 'a' approves the selected order", async () => {
  wrap(<Approvals />);
  expect(await screen.findByText(/R01 monthly index buy/)).toBeInTheDocument();
  expect(screen.getByText("reserve ok")).toBeInTheDocument();
  fireEvent.keyDown(window, { key: "a" });
  await waitFor(() => expect(posts).toContain("/api/v1/orders/7/approve"));
});

test("rules page shows English and compiled specs side by side", async () => {
  wrap(<Rules />);
  expect(await screen.findByText(/Put \$100 into the index/)).toBeInTheDocument();
  expect(screen.getByText("monthly_index_buy")).toBeInTheDocument();
});

test("app renders the demo badge and switches pages", async () => {
  wrap(<App />);
  expect(await screen.findByText(/DEMO · fixture data/)).toBeInTheDocument();
  fireEvent.click(screen.getByRole("tab", { name: /Rules$/ }));
  expect(await screen.findByText(/compiled rules.yaml/i)).toBeInTheDocument();
});
