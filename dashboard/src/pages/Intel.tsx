import { useState } from "react";
import { pct, post, useApi } from "../api";

type Row = { symbol: string; name: string; last: number; "1D": number | null; "1W": number | null; "1M": number | null; YTD: number | null; "1Y": number | null };
type Rate = { series: string; name: string; date: string; value: number; chg_1w_bp: number | null; chg_1m_bp: number | null };
type Story = { date: string; title: string; publisher: string; url: string; sentiment: number | null; llm_sentiment: number | null; event: string; sources: number; tickers: string[] };
type Market = {
  as_of: string; regime: string; indices: Row[]; sectors: Row[]; cross_asset: Row[]; rates: Rate[];
  vix: { last: number | null; percentile_1y: number | null }; breadth: { pct_above_sma200: number | null; pct_above_sma50: number | null; n: number };
  news_mood: { mood?: number | null; label?: string; percentile_1y?: number | null }; top_stories: Story[];
  calendar: { next_fomc: string | null; earnings_next_14d: { ticker: string; date: string }[] };
};

const c = (v: number | null | undefined) => (v === null || v === undefined ? "" : v > 0 ? "up" : v < 0 ? "down" : "");
const P = ({ v }: { v: number | null | undefined }) => <span className={c(v)}>{v === null || v === undefined ? "n/a" : `${v > 0 ? "+" : ""}${pct(v)}`}</span>;
const sent = (s: Story) => s.llm_sentiment ?? s.sentiment;

function Heat({ rows }: { rows: Row[] }) {
  return (
    <div className="grid grid-cols-2 md:grid-cols-4 gap-1">
      {rows.map((r) => {
        const v = r["1M"] ?? 0;
        const a = Math.min(Math.abs(v) / 0.08, 1);
        const bg = v >= 0 ? `rgba(0,200,83,${0.15 + 0.6 * a})` : `rgba(255,82,82,${0.15 + 0.6 * a})`;
        return (
          <div key={r.symbol} className="p-2 text-black" style={{ background: bg }} title={`${r.name} 1M`}>
            <div className="font-bold">{r.symbol}</div>
            <div className="text-[11px]">{r.name}</div>
            <div>{v >= 0 ? "+" : ""}{(v * 100).toFixed(1)}%</div>
          </div>
        );
      })}
    </div>
  );
}

function Quotes({ title, rows }: { title: string; rows: Row[] }) {
  return (
    <div className="panel">
      <div className="h">{title}</div>
      <table className="t">
        <thead><tr><th>sym</th><th>name</th><th>last</th><th>1D</th><th>1W</th><th>1M</th><th>YTD</th><th>1Y</th></tr></thead>
        <tbody>
          {rows.map((r) => (
            <tr key={r.symbol}><td>{r.symbol}</td><td className="text-term-dim">{r.name}</td><td>{r.last.toLocaleString()}</td>
              <td><P v={r["1D"]} /></td><td><P v={r["1W"]} /></td><td><P v={r["1M"]} /></td><td><P v={r.YTD} /></td><td><P v={r["1Y"]} /></td></tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function Stories({ rows, title }: { rows: Story[]; title: string }) {
  return (
    <div className="panel">
      <div className="h">{title}</div>
      {rows.length === 0 && <div className="text-term-dim">No stories in the window. Run <code>stock-agent news sync</code>.</div>}
      {rows.map((s, i) => (
        <div key={i} className="border-b border-term-line/60 py-1">
          <span className="text-term-dim">{s.date}</span>{" "}
          <span className={c(sent(s))}>{sent(s) === null ? "·" : (sent(s) as number).toFixed(2)}</span>{" "}
          <span className="border border-term-line px-1 text-[11px]">{s.event}</span>{" "}
          {s.url ? <a href={s.url} target="_blank" rel="noreferrer" className="hover:underline">{s.title}</a> : s.title}{" "}
          <span className="text-term-dim">· {s.publisher}{s.sources > 1 ? ` · ${s.sources} outlets` : ""}</span>
        </div>
      ))}
    </div>
  );
}

/** Market monitor: indices, sector heatmap, cross-asset, rates & credit, VIX, breadth, regime, news mood. */
export function MarketPage() {
  const [asOf, setAsOf] = useState("");
  const q = useApi<Market>("market", `/market${asOf ? `?as_of=${asOf}` : ""}`);
  const m = q.data;
  return (
    <div className="grid gap-3">
      <div className="flex gap-2 items-center">
        <span className="text-term-dim">as of</span>
        <input type="date" value={asOf} onChange={(e) => setAsOf(e.target.value)} aria-label="as of date" />
        <span className="text-term-dim">(blank = latest data; every number is what was known on that date)</span>
      </div>
      {q.error && <div className="panel down">{String(q.error)}</div>}
      {m && (
        <>
          <div className="panel flex gap-6 flex-wrap">
            <div><div className="h">as of</div>{m.as_of}</div>
            <div><div className="h">regime</div>{m.regime}</div>
            <div><div className="h">VIX</div>{m.vix.last ?? "n/a"} <span className="text-term-dim">({m.vix.percentile_1y ?? "n/a"} pct 1y)</span></div>
            <div><div className="h">breadth &gt; SMA200</div>{pct(m.breadth.pct_above_sma200, 0)}</div>
            <div><div className="h">news mood</div>{m.news_mood.label ?? "n/a"} <span className="text-term-dim">{m.news_mood.mood ?? ""}</span></div>
            <div><div className="h">next FOMC</div>{m.calendar.next_fomc ?? "n/a"}</div>
          </div>
          <div className="grid md:grid-cols-2 gap-3">
            <Quotes title="Indices" rows={m.indices} />
            <div className="panel"><div className="h">Sectors · 1 month</div><Heat rows={m.sectors} /></div>
            <Quotes title="Cross-asset" rows={m.cross_asset} />
            <div className="panel">
              <div className="h">Rates &amp; credit (FRED)</div>
              <table className="t">
                <thead><tr><th>series</th><th>name</th><th>%</th><th>Δ1w bp</th><th>Δ1m bp</th></tr></thead>
                <tbody>{m.rates.map((r) => (
                  <tr key={r.series}><td>{r.series}</td><td className="text-term-dim">{r.name}</td><td>{r.value.toFixed(2)}</td>
                    <td className={c(r.chg_1w_bp)}>{r.chg_1w_bp ?? ""}</td><td className={c(r.chg_1m_bp)}>{r.chg_1m_bp ?? ""}</td></tr>
                ))}</tbody>
              </table>
              <div className="text-term-dim mt-2">Earnings next 14d: {m.calendar.earnings_next_14d.map((e) => `${e.ticker} ${e.date}`).join(", ") || "none"}</div>
            </div>
          </div>
          <Stories rows={m.top_stories} title="Market stories (7 days)" />
        </>
      )}
    </div>
  );
}

type Ticker = {
  ticker: string; name: string; sector: string; as_of: string; last: number; price_date: string;
  performance: Record<string, number | null>; relative: Record<string, Record<string, number | null>>;
  risk: Record<string, number | null>; range_52w: Record<string, number | null>; technicals: Record<string, number | string | null>;
  fundamentals: Record<string, number | string | null>; calendar: Record<string, string | boolean | null>;
  news: Record<string, number | string | null>; stories: Story[]; peers: Record<string, number | string | null>[];
  related: { ticker: string; shared_stories: number }[];
};

const num = (v: unknown, d = 2) => (typeof v === "number" ? v.toLocaleString(undefined, { maximumFractionDigits: d }) : v === null || v === undefined ? "n/a" : String(v));
const big = (v: unknown) => {
  if (typeof v !== "number") return "n/a";
  for (const [div, s] of [[1e12, "T"], [1e9, "B"], [1e6, "M"]] as const) if (Math.abs(v) >= div) return `${(v / div).toFixed(1)}${s}`;
  return v.toFixed(2);
};

/** One-company terminal page: everything about a ticker on one screen, as of any date. */
export function TerminalPage() {
  const [input, setInput] = useState("MSFT");
  const [ticker, setTicker] = useState("MSFT");
  const [asOf, setAsOf] = useState("");
  const q = useApi<Ticker>("terminal", `/terminal/${ticker}${asOf ? `?as_of=${asOf}` : ""}`);
  const p = q.data;
  return (
    <div className="grid gap-3">
      <form className="flex gap-2 items-center" onSubmit={(e) => { e.preventDefault(); setTicker(input.trim().toUpperCase()); }}>
        <input value={input} onChange={(e) => setInput(e.target.value)} aria-label="ticker" className="w-28" />
        <input type="date" value={asOf} onChange={(e) => setAsOf(e.target.value)} aria-label="as of date" />
        <button className="btn" type="submit">GO</button>
      </form>
      {q.error && <div className="panel down">{String(q.error)}</div>}
      {p && (
        <>
          <div className="panel"><b className="text-term-green">{p.ticker}</b> {p.name} · {p.sector} · last <b>{num(p.last)}</b> ({p.price_date}) · 1D <P v={p.performance["1D"]} /> · as of {p.as_of}</div>
          <div className="panel">
            <div className="h">Performance</div>
            <table className="t">
              <thead><tr><th></th>{Object.keys(p.performance).map((k) => <th key={k}>{k}</th>)}</tr></thead>
              <tbody>
                <tr><td>{p.ticker}</td>{Object.values(p.performance).map((v, i) => <td key={i}><P v={v} /></td>)}</tr>
                {Object.entries(p.relative).map(([k, rel]) => (
                  <tr key={k}><td>{k.replace("_", " ")}</td>{Object.keys(p.performance).map((h) => <td key={h}>{h in rel ? <P v={rel[h]} /> : ""}</td>)}</tr>
                ))}
              </tbody>
            </table>
          </div>
          <div className="grid md:grid-cols-3 gap-3">
            <div className="panel"><div className="h">Risk &amp; technicals</div>
              {[["vol 30d", pct(p.risk.vol_30d as number)], ["vol 1y", pct(p.risk.vol_1y as number)], ["beta 1y", num(p.risk.beta_1y)],
                ["max DD 1y", pct(p.risk.max_dd_1y as number)], ["RSI 14", num(p.risk.rsi_14)], ["52w high / low", `${num(p.range_52w.high)} / ${num(p.range_52w.low)}`],
                ["from high", pct(p.range_52w.pct_from_high as number)], ["SMA50 / 200", `${num(p.technicals.sma50)} / ${num(p.technicals.sma200)}`], ["stage", num(p.technicals.stage)]]
                .map(([k, v]) => <div key={k} className="flex justify-between"><span className="text-term-dim">{k}</span><span>{v}</span></div>)}
            </div>
            <div className="panel"><div className="h">Fundamentals · point in time · filed {num(p.fundamentals.as_of_filing)}</div>
              {[["revenue", big(p.fundamentals.revenue_ttm)], ["net income", big(p.fundamentals.net_income_ttm)], ["free cash flow", big(p.fundamentals.free_cash_flow_ttm)],
                ["gross / op / net margin", `${pct(p.fundamentals.gross_margin as number)} / ${pct(p.fundamentals.operating_margin as number)} / ${pct(p.fundamentals.net_margin as number)}`],
                ["ROE", pct(p.fundamentals.roe as number)], ["debt / equity", num(p.fundamentals.debt_to_equity)], ["market cap", big(p.fundamentals.market_cap)],
                ["P/E · P/S", `${num(p.fundamentals.pe)} · ${num(p.fundamentals.ps)}`], ["FCF yield", pct(p.fundamentals.fcf_yield as number)]]
                .map(([k, v]) => <div key={k} className="flex justify-between"><span className="text-term-dim">{k}</span><span>{v}</span></div>)}
            </div>
            <div className="panel"><div className="h">Calendar &amp; news</div>
              {[["last report", num(p.calendar.last_report)], ["next report", `${num(p.calendar.next_report)}${p.calendar.next_report_estimated ? " (est.)" : ""}`],
                ["next FOMC", num(p.calendar.next_fomc)], ["stories 7d", num(p.news.stories_7d)], ["tone", `${num(p.news.tone)} (${num(p.news.sentiment_ewm)})`],
                ["attention z", num(p.news.attention_z)], ["in the news with", p.related.map((r) => r.ticker).join(", ") || "n/a"]]
                .map(([k, v]) => <div key={k} className="flex justify-between"><span className="text-term-dim">{k}</span><span>{v}</span></div>)}
            </div>
          </div>
          <Stories rows={p.stories} title="Top stories (30 days)" />
          {p.peers.length > 0 && (
            <div className="panel"><div className="h">Peers · {p.sector}</div>
              <table className="t"><thead><tr><th>peer</th><th>1M</th><th>YTD</th><th>P/E</th><th>vol 1y</th></tr></thead>
                <tbody>{p.peers.map((r) => (
                  <tr key={String(r.ticker)}><td>{String(r.ticker)}</td><td><P v={r["1M"] as number} /></td><td><P v={r.YTD as number} /></td><td>{num(r.pe)}</td><td>{pct(r.vol_1y as number)}</td></tr>
                ))}</tbody></table>
            </div>
          )}
        </>
      )}
    </div>
  );
}

type Ev = { id: string; kind: string; text: string; date: string | null; title: string; url: string };
type AskOut = {
  question: string; as_of: string; answer: string; abstained: boolean; confidence: string; route: { sources?: string[]; tickers?: string[] };
  sentences: { text: string; cites: string[] }[]; evidence: Ev[]; sql: { sql: string; rows: unknown[] } | null; dropped: { text: string; reason: string }[]; trace: string[];
};
const EXAMPLES = [
  "Why was Microsoft in the news and how has the stock done this month?",
  "Which company has the highest revenue?",
  "What is the 10-year Treasury yield?",
  "What does Costco do?",
  "Should I buy Apple stock?",
];

/** Multi-source RAG: routed retrieval → cited answer → verification, with the whole trace visible. */
export function AskPage() {
  const [q, setQ] = useState(EXAMPLES[0]);
  const [asOf, setAsOf] = useState("2024-06-28");
  const [out, setOut] = useState<AskOut | null>(null);
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  const [open, setOpen] = useState<string | null>(null);
  const run = async (question: string) => {
    setBusy(true); setErr(""); setOut(null);
    try {
      setOut(await post<AskOut>("/ask", { question, as_of: asOf || null }));
    } catch (e) {
      setErr(String(e));
    }
    setBusy(false);
  };
  return (
    <div className="grid gap-3">
      <form className="flex gap-2 flex-wrap" onSubmit={(e) => { e.preventDefault(); void run(q); }}>
        <input className="flex-1 min-w-[300px]" value={q} onChange={(e) => setQ(e.target.value)} aria-label="question" />
        <input type="date" value={asOf} onChange={(e) => setAsOf(e.target.value)} aria-label="as of date" />
        <button className="btn" disabled={busy} type="submit">{busy ? "…" : "ASK"}</button>
      </form>
      <div className="flex gap-2 flex-wrap text-[12px]">
        {EXAMPLES.map((x) => <button key={x} className="btn" onClick={() => { setQ(x); void run(x); }}>{x}</button>)}
      </div>
      {err && <div className="panel down">{err}</div>}
      {out && (
        <>
          <div className={`panel ${out.abstained ? "border-term-red" : "border-term-green"}`}>
            <div className="h">{out.abstained ? "abstained" : "answer"} · confidence {out.confidence} · as of {out.as_of}</div>
            {out.sentences.length > 0
              ? out.sentences.map((s, i) => (
                <p key={i} className="mb-1">{s.text}{" "}
                  {s.cites.map((c) => <button key={c} className="text-term-green hover:underline" onClick={() => setOpen(c)}>[{c}]</button>)}
                </p>))
              : <p>{out.answer}</p>}
          </div>
          <div className="grid md:grid-cols-2 gap-3">
            <div className="panel">
              <div className="h">Evidence ({out.evidence.length}) · click a citation to highlight</div>
              {out.evidence.map((e) => (
                <div key={e.id} className={`border-b border-term-line/60 py-1 ${open === e.id ? "bg-term-line" : ""}`}>
                  <b>{e.id}</b> <span className="text-term-dim">{e.kind} · {e.date ?? ""}</span>
                  <div className="text-[12px]">{e.text.slice(0, 400)}</div>
                </div>
              ))}
            </div>
            <div className="panel">
              <div className="h">Pipeline trace</div>
              {out.trace.map((t, i) => <div key={i}>→ {t}</div>)}
              {out.sql && <><div className="h mt-2">Generated SQL (validated, as-of views)</div><pre>{out.sql.sql}</pre></>}
              {out.dropped.length > 0 && <><div className="h mt-2">Dropped by verification</div>
                {out.dropped.map((d, i) => <div key={i} className="down">{d.text} — {d.reason}</div>)}</>}
            </div>
          </div>
        </>
      )}
    </div>
  );
}

/** News explorer: scored, de-duplicated, point-in-time headlines for a ticker or the market. */
export function NewsPage() {
  const [input, setInput] = useState("");
  const [ticker, setTicker] = useState("");
  const [asOf, setAsOf] = useState("2024-06-28");
  const [days, setDays] = useState(30);
  const q = useApi<Story[]>("news", `/news?days=${days}&limit=50${ticker ? `&ticker=${ticker}` : ""}${asOf ? `&as_of=${asOf}` : ""}`);
  const rows = q.data ?? [];
  const scored = rows.filter((r) => sent(r) !== null);
  const avg = scored.length ? scored.reduce((a, r) => a + (sent(r) as number), 0) / scored.length : null;
  const events = rows.reduce<Record<string, number>>((a, r) => ({ ...a, [r.event]: (a[r.event] ?? 0) + 1 }), {});
  return (
    <div className="grid gap-3">
      <form className="flex gap-2 items-center" onSubmit={(e) => { e.preventDefault(); setTicker(input.trim().toUpperCase()); }}>
        <input value={input} onChange={(e) => setInput(e.target.value)} placeholder="ticker (blank = market)" aria-label="ticker" className="w-40" />
        <input type="date" value={asOf} onChange={(e) => setAsOf(e.target.value)} aria-label="as of date" />
        <select value={days} onChange={(e) => setDays(Number(e.target.value))} aria-label="window">
          {[7, 30, 90, 365].map((d) => <option key={d} value={d}>{d} days</option>)}
        </select>
        <button className="btn" type="submit">GO</button>
      </form>
      <div className="panel flex gap-6 flex-wrap">
        <div><div className="h">stories</div>{rows.length}</div>
        <div><div className="h">avg tone</div><span className={c(avg)}>{avg === null ? "n/a" : avg.toFixed(2)}</span></div>
        <div><div className="h">events</div>{Object.entries(events).sort((a, b) => b[1] - a[1]).map(([k, v]) => `${k} ${v}`).join(" · ") || "n/a"}</div>
      </div>
      <Stories rows={rows} title={`${ticker || "Market"} news · ${days} days to ${asOf || "today"}`} />
    </div>
  );
}
