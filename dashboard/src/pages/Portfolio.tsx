import { useMemo } from "react";
import LineChart from "../components/LineChart";
import { cls, pct, useApi, usd } from "../api";

type Position = { ticker: string; qty: number; value: number; gain: number; weight: number; sector: string };
type Snapshot = {
  profile: string; as_of: string; nav: number; cash: number; tbill: number; reserve_pct: number;
  tech_pct: number; positions: Position[]; pending_approvals: number;
};
type NavRow = { date: string; nav: number; flows: number };
type Perf = { twr: number; twr_ann: number; mwr: number; max_drawdown: number; sharpe: number };
type EventRow = { id: number; date: string; rule_id: string; ticker: string | null; decision: string; reason: string };
type Weekly = { data: { upcoming_next_week: { type: string; ticker?: string; date?: string; detail?: string }[] } };

export function Kpi({ label, value, tone }: { label: string; value: string; tone?: string }) {
  return (
    <div className="panel">
      <div className="h">{label}</div>
      <div className={`text-xl ${tone ?? ""}`}>{value}</div>
    </div>
  );
}

export function Overview() {
  const snap = useApi<Snapshot>("portfolio", "/portfolio", 30000);
  const nav = useApi<NavRow[]>("nav", "/nav");
  const perf = useApi<Perf>("perf", "/performance");
  const events = useApi<EventRow[]>("events", "/events?limit=25");
  const weekly = useApi<Weekly>("weekly", "/reports/weekly/latest");
  const series = useMemo(
    () => [{ name: "NAV", color: "#ffb000", points: (nav.data ?? []).map((r) => ({ date: r.date, value: r.nav })) }],
    [nav.data],
  );
  if (snap.isLoading) return <div>loading…</div>;
  if (snap.error || !snap.data) return <div className="down">API unavailable: {String(snap.error)}</div>;
  const s = snap.data;
  const p = perf.data;
  return (
    <div className="grid gap-3">
      <div className="grid grid-cols-2 md:grid-cols-6 gap-3">
        <Kpi label={`NAV · ${s.as_of}`} value={usd(s.nav)} />
        <Kpi label="TWR (since start)" value={pct(p?.twr)} tone={cls(p?.twr)} />
        <Kpi label="MWR (XIRR)" value={pct(p?.mwr)} tone={cls(p?.mwr)} />
        <Kpi label="Max drawdown" value={pct(p?.max_drawdown)} tone="down" />
        <Kpi label="Reserve (cash+T-bills)" value={pct(s.reserve_pct)} />
        <Kpi label="Tech weight" value={pct(s.tech_pct)} tone={s.tech_pct > 0.35 ? "down" : ""} />
      </div>
      <div className="panel"><div className="h">NAV</div><LineChart series={series} /></div>
      <div className="grid md:grid-cols-3 gap-3">
        <div className="panel">
          <div className="h">Allocation</div>
          <table className="t"><thead><tr><th>Ticker</th><th>Weight</th><th>Value</th><th>Gain</th></tr></thead>
            <tbody>
              {s.positions.map((x) => (
                <tr key={x.ticker}><td>{x.ticker}</td><td>{pct(x.weight)}</td><td>{usd(x.value)}</td>
                  <td className={cls(x.gain)}>{usd(x.gain)}</td></tr>
              ))}
              <tr><td>CASH</td><td>{pct(s.cash / s.nav)}</td><td>{usd(s.cash)}</td><td /></tr>
              <tr><td>T-BILLS</td><td>{pct(s.tbill / s.nav)}</td><td>{usd(s.tbill)}</td><td /></tr>
            </tbody>
          </table>
        </div>
        <div className="panel">
          <div className="h">Next week</div>
          {(weekly.data?.data.upcoming_next_week ?? []).length === 0 && <div className="text-term-dim">nothing scheduled</div>}
          {(weekly.data?.data.upcoming_next_week ?? []).map((u, i) => (
            <div key={i}>{u.type === "fomc_week" ? "FOMC week · buys paused (R08)" : `Earnings ${u.ticker} ${u.date}`}</div>
          ))}
          <div className="h mt-3">Approvals waiting</div>
          <div className={s.pending_approvals ? "text-xl" : "text-term-dim"}>{s.pending_approvals}</div>
        </div>
        <div className="panel overflow-auto max-h-80">
          <div className="h">Recent rule events</div>
          {(events.data ?? []).map((e) => (
            <div key={e.id} className="border-b border-term-line/50 py-0.5">
              <span className="text-term-dim">{e.date}</span> <b>{e.rule_id}</b> {e.ticker ?? ""}{" "}
              <span className={e.decision === "block" ? "down" : e.decision === "fire" ? "up" : ""}>{e.decision}</span>{" "}
              <span className="text-term-dim">{e.reason}</span>
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}

type Lot = {
  id: number; ticker: string; qty: number; basis: number; acquired: string; price: number; gain: number;
  term: string; to_stop_pct: number | null; to_trim_pct: number | null; trimmed: boolean; source_rule: string | null;
};

export function Positions() {
  const lots = useApi<Lot[]>("lots", "/lots");
  return (
    <div className="panel overflow-auto">
      <div className="h">Open lots (each fill is a lot with its own basis)</div>
      <table className="t">
        <thead><tr><th>Lot</th><th>Ticker</th><th>Qty</th><th>Basis</th><th>Price</th><th>Gain</th><th>Term</th>
          <th>To stop</th><th>To trim</th><th>Acquired</th><th>Rule</th></tr></thead>
        <tbody>
          {(lots.data ?? []).map((l) => (
            <tr key={l.id}>
              <td>{l.id}</td><td>{l.ticker}</td><td>{l.qty.toFixed(4)}</td><td>{l.basis.toFixed(2)}</td>
              <td>{l.price.toFixed(2)}</td><td className={cls(l.gain)}>{usd(l.gain)}</td><td>{l.term}</td>
              <td className="down">{pct(l.to_stop_pct)}</td><td className="up">{l.trimmed ? "trimmed" : pct(l.to_trim_pct)}</td>
              <td>{l.acquired}</td><td>{l.source_rule ?? "intent"}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

type Track = { nav: { date: string; nav: number }[]; benchmark: { date: string; index: number }[] };

export function TrackRecord() {
  const tr = useApi<Track>("track", "/track-record");
  const series = useMemo(() => {
    const nav = tr.data?.nav ?? [];
    const base = nav.length ? nav[0].nav : 1;
    return [
      { name: "Paper portfolio (NAV / start)", color: "#ffb000", points: nav.map((r) => ({ date: String(r.date), value: r.nav / base })) },
      { name: "SPY (price / start)", color: "#4fc3f7", points: (tr.data?.benchmark ?? []).map((r) => ({ date: r.date, value: r.index })) },
    ];
  }, [tr.data]);
  return (
    <div className="panel">
      <div className="h">Track record: paper NAV vs SPY since the first run (stock-agent run-daily --profile forward_test)</div>
      {!tr.data?.nav.length && <div className="text-term-dim">No history yet: run the daily graph for a few days.</div>}
      <LineChart series={series} height={360} />
      <div className="text-term-dim mt-2">NAV includes monthly deposits; compare with care. Paper only.</div>
    </div>
  );
}
