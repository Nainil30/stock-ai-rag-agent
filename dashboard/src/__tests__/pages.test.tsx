import { render, screen, fireEvent, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import type { ReactNode } from "react";
import App from "../App";
import { Approvals, Rules } from "../pages/Rules";
import { Overview } from "../pages/Portfolio";
import { AskPage, MarketPage } from "../pages/Intel";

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
  "/api/v1/market": {
    as_of: "2024-06-28", regime: "uptrend, calm",
    indices: [{ symbol: "SPY", name: "S&P 500", last: 544.22, "1D": -0.004, "1W": -0.001, "1M": 0.034, YTD: 0.145, "1Y": 0.247 }],
    sectors: [{ symbol: "XLK", name: "Technology", last: 226.23, "1D": -0.001, "1W": -0.009, "1M": 0.054, YTD: 0.175, "1Y": 0.324 }],
    cross_asset: [], rates: [{ series: "DGS10", name: "10-year Treasury yield", date: "2024-06-27", value: 4.29, chg_1w_bp: 4, chg_1m_bp: -25 }],
    vix: { last: 12.44, percentile_1y: 0.07 }, breadth: { pct_above_sma200: 0.8, pct_above_sma50: 0.6, n: 5 },
    news_mood: { mood: 0.3, label: "risk-on" },
    top_stories: [{ date: "2024-06-28", title: "Inflation cools", publisher: "W", url: "", sentiment: 0.5, llm_sentiment: null, event: "macro", sources: 1, tickers: [] }],
    calendar: { next_fomc: "2024-07-30", earnings_next_14d: [{ ticker: "JPM", date: "2024-07-12" }] },
  },
};

const posts: string[] = [];

beforeEach(() => {
  posts.length = 0;
  vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
    if (init?.method === "POST") {
      posts.push(url);
      if (url.endsWith("/ask")) {
        return new Response(JSON.stringify({
          question: "q", as_of: "2024-06-28", answer: "MSFT closed at 446.95. [px:MSFT]", abstained: false, confidence: "high",
          route: { sources: ["prices"], tickers: ["MSFT"] }, sentences: [{ text: "MSFT closed at 446.95.", cites: ["px:MSFT"] }],
          evidence: [{ id: "px:MSFT", kind: "price", text: "MSFT last close 446.95", date: "2024-06-28", title: "", url: "" }],
          sql: null, dropped: [], trace: ["route: sources=['prices']", "verified 1 sentences, dropped 0"],
        }), { status: 200 });
      }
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

test("market monitor shows indices, rates and the regime", async () => {
  wrap(<MarketPage />);
  expect(await screen.findByText("uptrend, calm")).toBeInTheDocument();
  expect(screen.getByText("S&P 500")).toBeInTheDocument();
  expect(screen.getByText("10-year Treasury yield")).toBeInTheDocument();
  expect(screen.getByText(/JPM 2024-07-12/)).toBeInTheDocument();
});

test("ask page shows a cited answer and the pipeline trace", async () => {
  wrap(<AskPage />);
  fireEvent.click(screen.getByRole("button", { name: "ASK" }));
  expect(await screen.findByText("MSFT closed at 446.95.")).toBeInTheDocument();
  expect(screen.getByText(/verified 1 sentences/)).toBeInTheDocument();
  expect(posts).toContain("/api/v1/ask");
});
