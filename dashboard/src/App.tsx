import { useEffect, useState } from "react";
import { setShowAmounts, useApi } from "./api";
import { Overview, Positions, TrackRecord } from "./pages/Portfolio";
import { Approvals, RuleLog, Rules } from "./pages/Rules";
import { BacktestLab, Copilot, OpsPage, Research } from "./pages/Lab";
import { AskPage, MarketPage, NewsPage, TerminalPage } from "./pages/Intel";

// Alt+1…0 reach the first ten pages; the rest are a click away.
const PAGES = [
  ["Market", MarketPage], ["Terminal", TerminalPage], ["Ask", AskPage], ["News", NewsPage],
  ["Overview", Overview], ["Approvals", Approvals], ["Positions", Positions], ["Rule Log", RuleLog],
  ["Research", Research], ["Backtest Lab", BacktestLab], ["Copilot", Copilot], ["Rules", Rules],
  ["Ops", OpsPage], ["Track Record", TrackRecord],
] as const;

type Meta = { profile: string; demo: boolean; llm_provider: string; show_amounts?: boolean };

export default function App() {
  const [page, setPage] = useState(0);
  const meta = useApi<Meta>("meta", "/meta");
  if (meta.data) setShowAmounts(meta.data.show_amounts !== false);
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.target as HTMLElement).tagName === "INPUT") return;
      const n = Number(e.key);
      if (e.altKey && n >= 0 && n <= 9) setPage(n === 0 ? 9 : n - 1);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);
  const Page = PAGES[page][1];
  return (
    <div className="min-h-full p-3">
      <header className="flex items-center gap-3 border-b border-term-line pb-2 mb-3 flex-wrap">
        <span className="text-term-green font-bold">STOCK-AGENT</span>
        <span className="text-term-dim">market intelligence · multi-source RAG · rule-governed paper portfolio</span>
        {meta.data?.demo && <span className="border border-term-red text-term-red px-1">DEMO · fixture data · FakeLLM</span>}
        {meta.data && <span className="text-term-dim">profile {meta.data.profile} · llm {meta.data.llm_provider}</span>}
        {meta.data?.show_amounts === false && <span className="border border-term-amber px-1">PRIVACY MODE · amounts hidden</span>}
        <nav className="flex gap-1 ml-auto flex-wrap" role="tablist">
          {PAGES.map(([name], i) => (
            <button key={name} role="tab" aria-selected={i === page} title={i < 10 ? `Alt+${(i + 1) % 10}` : name}
              className={`px-2 ${i === page ? "bg-term-amber text-black" : "text-term-amber"}`} onClick={() => setPage(i)}>
              {i < 10 ? `${(i + 1) % 10} ` : ""}{name}
            </button>
          ))}
        </nav>
      </header>
      <Page />
      <footer className="text-term-dim mt-6 text-[11px]">Paper trading only. The LLM never decides or sizes a trade. Educational; not investment or tax advice.</footer>
    </div>
  );
}
