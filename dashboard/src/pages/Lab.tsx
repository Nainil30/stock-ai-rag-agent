import { useMemo, useState } from "react";
import { Bar, BarChart, CartesianGrid, ErrorBar, Line, LineChart as RLine, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import LineChart from "../components/LineChart";
import { get, pct, post, postStream, useApi } from "../api";

type Claim = { text: string; citations: string[] };
type Memo = {
  ticker: string; as_of: string; thesis: string; business_summary: string; no_thesis: boolean; confidence: string;
  claims: Claim[]; risks: Claim[]; key_metrics: { name: string; value: string; fact_id: string }[];
  data_gaps: string[]; check_errors: string[]; sources?: Record<string, string>;
};

export function Research() {
  const [ticker, setTicker] = useState("AAPL");
  const [memo, setMemo] = useState<Memo | null>(null);
  const [src, setSrc] = useState<string | null>(null);
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  const load = async (fresh: boolean) => {
    setErr(""); setBusy(true);
    try {
      setMemo(fresh ? await post<Memo>("/agents/research", { ticker }) : await get<Memo>(`/memos/${ticker}`));
    } catch (e) { setErr(String(e)); setMemo(null); }
    setBusy(false);
  };
  const cite = (c: string) => (
    <button key={c} className="text-term-blue underline mr-2" onClick={() => setSrc(c)}>[{c.split(":").slice(0, 3).join(":")}]</button>
  );
  return (
    <div className="grid md:grid-cols-3 gap-3">
      <div className="panel md:col-span-2">
        <div className="flex gap-2 mb-3">
          <input aria-label="ticker" value={ticker} onChange={(e) => setTicker(e.target.value.toUpperCase())} />
          <button className="btn" onClick={() => void load(false)}>latest memo</button>
          <button className="btn" disabled={busy} onClick={() => void load(true)}>{busy ? "researching…" : "research now"}</button>
        </div>
        {err && <div className="down">{err}</div>}
        {memo && (
          <div>
            <div className="h">{memo.ticker} · as of {memo.as_of} · confidence {memo.confidence}</div>
            <div className="text-lg mb-2">{memo.no_thesis ? <span className="down">No grounded thesis (R18 will block new buys)</span> : `“${memo.thesis}”`}</div>
            <div className="text-term-dim mb-2">{memo.business_summary}</div>
            <div className="h">Claims</div>
            {memo.claims.map((c, i) => <div key={i}>• {c.text} {c.citations.map(cite)}</div>)}
            <div className="h mt-2">Risks</div>
            {memo.risks.map((c, i) => <div key={i}>• {c.text} {c.citations.map(cite)}</div>)}
            {memo.data_gaps.length > 0 && <div className="mt-2 text-term-dim">Data gaps: {memo.data_gaps.join("; ")}</div>}
            {memo.check_errors.length > 0 && <div className="mt-2 down">Citation check: {memo.check_errors.join("; ")}</div>}
          </div>
        )}
      </div>
      <div className="panel overflow-auto max-h-[70vh]">
        <div className="h">Source</div>
        <div className="text-term-dim break-all mb-1">{src}</div>
        <pre>{src && memo?.sources ? memo.sources[src] ?? "(source text not stored)" : "click a citation"}</pre>
      </div>
    </div>
  );
}

type SeriesRow = { date: string; nav: number; twr_index: number; drawdown: number };
type CI = [number, number, number];
type BtResult = {
  run_id: string; summary_md: string; rules_series: SeriesRow[]; baseline_series: SeriesRow[];
  metrics: { rules: Record<string, number>; rules_ci: Record<string, CI>; baseline: Record<string, number>; diff_vs_baseline_ci: Record<string, CI> };
  regimes: Record<string, string | number>[];
};
type Ablation = { rule_id: string; d_sharpe: number; d_sharpe_lo: number; d_sharpe_hi: number }[];

export function BacktestLab() {
  const [form, setForm] = useState({ start: "2018-01-02", end: "2021-12-31", reps: 500 });
  const [status, setStatus] = useState("");
  const [res, setRes] = useState<BtResult | null>(null);
  const abl = useApi<Ablation>("ablation", "/backtests/ablation/latest");
  const run = async () => {
    setStatus("submitting…");
    const { job_id } = await post<{ job_id: string }>("/backtests", form);
    for (;;) {
      const j = await get<{ status: string; result: BtResult & { error?: string } }>(`/backtests/${job_id}`);
      setStatus(j.status);
      if (j.status !== "running") { if (j.status === "done") setRes(j.result); else setStatus(`failed: ${j.result?.error}`); break; }
      await new Promise((r) => setTimeout(r, 1000));
    }
  };
  const eq = useMemo(() => res ? [
    { name: "Rules (TWR index)", color: "#ffb000", points: res.rules_series.map((r) => ({ date: r.date, value: r.twr_index })) },
    { name: "Baseline R01 only", color: "#4fc3f7", points: res.baseline_series.map((r) => ({ date: r.date, value: r.twr_index })) },
  ] : [], [res]);
  const keys = ["twr_ann", "volatility", "sharpe", "sortino", "max_drawdown", "calmar", "cvar95"];
  const isPct = (k: string) => !["sharpe", "sortino", "calmar"].includes(k);
  const fmt = (k: string, v: number) => (isPct(k) ? pct(v, 2) : v?.toFixed(2));
  return (
    <div className="grid gap-3">
      <div className="panel flex gap-2 items-center flex-wrap">
        <span className="h mb-0">Window</span>
        <input aria-label="start" value={form.start} onChange={(e) => setForm({ ...form, start: e.target.value })} />
        <input aria-label="end" value={form.end} onChange={(e) => setForm({ ...form, end: e.target.value })} />
        <span className="h mb-0">Bootstrap reps</span>
        <input aria-label="reps" type="number" value={form.reps} onChange={(e) => setForm({ ...form, reps: Number(e.target.value) })} />
        <button className="btn" onClick={() => void run()}>run backtest</button>
        <span className="text-term-dim">{status}</span>
      </div>
      {res && (
        <>
          <div className="panel"><div className="h">Equity (TWR index) vs baseline · {res.run_id}</div><LineChart series={eq} /></div>
          <div className="grid md:grid-cols-2 gap-3">
            <div className="panel">
              <div className="h">Metrics (95% stationary-bootstrap CIs)</div>
              <table className="t"><thead><tr><th>Metric</th><th>Rules</th><th>CI</th><th>Baseline</th><th>Δ CI</th></tr></thead>
                <tbody>{keys.map((k) => {
                  const ci = res.metrics.rules_ci[k]; const d = res.metrics.diff_vs_baseline_ci[k];
                  const sig = d && (d[1] > 0 || d[2] < 0);
                  return (<tr key={k}><td>{k}</td><td>{fmt(k, res.metrics.rules[k])}</td>
                    <td className="text-term-dim">{ci ? `[${fmt(k, ci[1])}, ${fmt(k, ci[2])}]` : ""}</td>
                    <td>{fmt(k, res.metrics.baseline[k])}</td>
                    <td className={sig ? (d[0] > 0 ? "up" : "down") : "text-term-dim"}>{d ? `${fmt(k, d[0])} [${fmt(k, d[1])}, ${fmt(k, d[2])}]` : ""}</td></tr>);
                })}</tbody>
              </table>
            </div>
            <div className="panel">
              <div className="h">Underwater (drawdown)</div>
              <ResponsiveContainer width="100%" height={220}>
                <RLine data={res.rules_series.map((r, i) => ({ date: r.date, rules: r.drawdown, baseline: res.baseline_series[i]?.drawdown }))}>
                  <CartesianGrid stroke="#161616" /><XAxis dataKey="date" hide /><YAxis stroke="#8a8a8a" tickFormatter={(v) => pct(v, 0)} />
                  <Tooltip contentStyle={{ background: "#000", border: "1px solid #262626" }} />
                  <Line dataKey="rules" stroke="#ffb000" dot={false} /><Line dataKey="baseline" stroke="#4fc3f7" dot={false} />
                </RLine>
              </ResponsiveContainer>
            </div>
          </div>
          <div className="panel overflow-auto"><div className="h">Regimes</div>
            <table className="t"><thead><tr><th>Regime</th><th>Series</th><th>TWR</th><th>Max DD</th><th>Sharpe</th></tr></thead>
              <tbody>{res.regimes.map((r, i) => (<tr key={i}><td>{String(r.regime)}</td><td>{String(r.series)}</td>
                <td>{pct(Number(r.twr))}</td><td>{pct(Number(r.max_drawdown))}</td><td>{Number(r.sharpe).toFixed(2)}</td></tr>))}</tbody></table>
          </div>
        </>
      )}
      <div className="panel">
        <div className="h">Ablation: effect of each rule on Sharpe (current − without), 95% CI · from the latest `backtest --full`</div>
        {(abl.data ?? []).length === 0 ? <div className="text-term-dim">Run `stock-agent backtest --full` to populate.</div> : (
          <ResponsiveContainer width="100%" height={300}>
            <BarChart data={(abl.data ?? []).map((a) => ({ ...a, err: [a.d_sharpe - a.d_sharpe_lo, a.d_sharpe_hi - a.d_sharpe] }))} layout="vertical">
              <CartesianGrid stroke="#161616" /><XAxis type="number" stroke="#8a8a8a" /><YAxis type="category" dataKey="rule_id" stroke="#8a8a8a" />
              <Tooltip contentStyle={{ background: "#000", border: "1px solid #262626" }} />
              <Bar dataKey="d_sharpe" fill="#ffb000"><ErrorBar dataKey="err" stroke="#8a8a8a" /></Bar>
            </BarChart>
          </ResponsiveContainer>
        )}
      </div>
    </div>
  );
}

type Rec = {
  question: string; candidate_id: number; verdict: string; rationale: string; caveats: string[]; diff: string[];
  results_table: { rules: string; window: string; twr_ann: number; sharpe: number; max_drawdown: number }[];
  ci_summary: Record<string, CI>;
};

export function Copilot() {
  const [q, setQ] = useState("What if the stop loss were 20%?");
  const [log, setLog] = useState<string[]>([]);
  const [rec, setRec] = useState<Rec | null>(null);
  const [applied, setApplied] = useState("");
  const ask = async () => {
    setLog([]); setRec(null); setApplied("");
    await postStream("/agents/copilot", { question: q }, (ev, data) => {
      if (ev === "tool") { const t = JSON.parse(data); setLog((l) => [...l, `${t.ok ? "✓" : "✗"} ${t.name}(${JSON.stringify(t.arguments)})`]); }
      else if (ev === "recommendation") setRec(JSON.parse(data));
      else if (ev === "error") setLog((l) => [...l, `error: ${data}`]);
    });
  };
  const apply = async () => {
    if (!rec) return;
    const out = await post<{ applied: boolean; diff: string[]; note?: string }>(`/rules/candidates/${rec.candidate_id}/apply`, { confirm: true });
    setApplied(out.applied ? "applied to rules.yaml" : out.note ?? "not applied");
  };
  return (
    <div className="grid md:grid-cols-2 gap-3">
      <div className="panel">
        <div className="flex gap-2"><input className="flex-1" aria-label="question" value={q} onChange={(e) => setQ(e.target.value)} />
          <button className="btn" onClick={() => void ask()}>ask</button></div>
        <div className="h mt-3">Tool calls</div>
        <pre>{log.join("\n")}</pre>
      </div>
      <div className="panel">
        <div className="h">Recommendation (verdict computed by code)</div>
        {rec && (
          <div>
            <div className={`text-2xl ${rec.verdict === "adopt" ? "up" : rec.verdict === "reject" ? "down" : ""}`}>{rec.verdict.toUpperCase()}</div>
            <div className="my-2">{rec.rationale}</div>
            <table className="t"><thead><tr><th>Rules</th><th>Window</th><th>TWR ann.</th><th>Sharpe</th><th>Max DD</th></tr></thead>
              <tbody>{rec.results_table.map((r, i) => (<tr key={i}><td>{r.rules}</td><td>{r.window}</td><td>{pct(r.twr_ann)}</td>
                <td>{r.sharpe.toFixed(2)}</td><td>{pct(r.max_drawdown)}</td></tr>))}</tbody></table>
            <div className="h mt-2">Δ (candidate − current), 95% CI on OOS</div>
            {Object.entries(rec.ci_summary).map(([k, v]) => <div key={k}>{k}: {v[0].toFixed(4)} [{v[1].toFixed(4)}, {v[2].toFixed(4)}]</div>)}
            <div className="h mt-2">Diff</div><pre>{rec.diff.join("\n")}</pre>
            <div className="text-term-dim">{rec.caveats.join(" · ")}</div>
            <button className="btn mt-2" onClick={() => void apply()}>apply candidate #{rec.candidate_id}</button> <span>{applied}</span>
          </div>
        )}
      </div>
    </div>
  );
}

type Ops = { calls: number; usd: number; cache_hit_rate: number; by_day: { day: string; usd: number; calls: number; input: number; output: number }[];
  by_task: { task: string; model: string; calls: number; usd: number; p50: number; p95: number }[] };
type Evals = { history: { run: string; live: boolean; metrics: Record<string, Record<string, number>> }[]; markdown: string };

export function OpsPage() {
  const ops = useApi<Ops>("ops", "/ops/llm");
  const ev = useApi<Evals>("evals", "/evals/latest");
  const trend = (ev.data?.history ?? []).map((h) => ({ run: h.run.slice(0, 8), compiler: h.metrics.compiler?.em_paraphrase,
    injection: h.metrics.injection ? 1 - h.metrics.injection.attack_success_rate : undefined }));
  return (
    <div className="grid gap-3">
      <div className="grid grid-cols-3 gap-3">
        <div className="panel"><div className="h">LLM calls</div><div className="text-xl">{ops.data?.calls ?? 0}</div></div>
        <div className="panel"><div className="h">Spend (local models are $0)</div><div className="text-xl">${(ops.data?.usd ?? 0).toFixed(4)}</div></div>
        <div className="panel"><div className="h">Cache hit rate</div><div className="text-xl">{pct(ops.data?.cache_hit_rate)}</div></div>
      </div>
      <div className="panel"><div className="h">Latency and cost by task</div>
        <table className="t"><thead><tr><th>Task</th><th>Model</th><th>Calls</th><th>USD</th><th>p50 ms</th><th>p95 ms</th></tr></thead>
          <tbody>{(ops.data?.by_task ?? []).map((t, i) => (<tr key={i}><td>{t.task}</td><td>{t.model}</td><td>{t.calls}</td>
            <td>{t.usd.toFixed(4)}</td><td>{Math.round(t.p50)}</td><td>{Math.round(t.p95)}</td></tr>))}</tbody></table>
      </div>
      <div className="panel"><div className="h">Eval score trend</div>
        <ResponsiveContainer width="100%" height={200}>
          <RLine data={trend}><CartesianGrid stroke="#161616" /><XAxis dataKey="run" stroke="#8a8a8a" /><YAxis domain={[0, 1]} stroke="#8a8a8a" />
            <Tooltip contentStyle={{ background: "#000", border: "1px solid #262626" }} />
            <Line dataKey="compiler" stroke="#ffb000" /><Line dataKey="injection" stroke="#00d26a" /></RLine>
        </ResponsiveContainer>
      </div>
      <div className="panel"><div className="h">Latest eval table</div><pre>{ev.data?.markdown}</pre></div>
    </div>
  );
}
