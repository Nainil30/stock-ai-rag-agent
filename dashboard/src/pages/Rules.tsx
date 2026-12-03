import { useEffect, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { post, usd, useApi } from "../api";

type Trace = { rule_id: string; decision: string; reason: string };
type Pending = {
  id: number; ticker: string; side: string; notional: number | null; qty: number | null; rule_id: string | null;
  intent_id: number | null; reason: string; thesis: string | null; memo_id: number | null; fill_date: string;
  tranches: number; trace: Trace[];
};

/** Approvals with keyboard shortcuts: j/k move, a approve, r reject. */
export function Approvals() {
  const q = useApi<Pending[]>("approvals", "/approvals", 10000);
  const qc = useQueryClient();
  const [sel, setSel] = useState(0);
  const [msg, setMsg] = useState("");
  const rows = q.data ?? [];
  const act = async (kind: "approve" | "reject", id: number) => {
    try {
      const out = await post(`/orders/${id}/${kind}`, kind === "reject" ? { reason: "rejected in dashboard" } : {});
      setMsg(`${kind} #${id}: ${JSON.stringify(out)}`);
    } catch (e) {
      setMsg(String(e));
    }
    await qc.invalidateQueries();
  };
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.target as HTMLElement).tagName === "INPUT") return;
      if (e.key === "j") setSel((s) => Math.min(s + 1, rows.length - 1));
      if (e.key === "k") setSel((s) => Math.max(s - 1, 0));
      if (e.key === "a" && rows[sel]) void act("approve", rows[sel].id);
      if (e.key === "r" && rows[sel]) void act("reject", rows[sel].id);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  });
  return (
    <div className="grid gap-3">
      <div className="text-term-dim">Keys: <b>j/k</b> move · <b>a</b> approve · <b>r</b> reject. Orders are paper only.</div>
      {msg && <div className="panel text-term-dim">{msg}</div>}
      {rows.length === 0 && <div className="panel text-term-dim">No orders waiting for approval.</div>}
      {rows.map((o, i) => (
        <div key={o.id} className={`panel ${i === sel ? "border-term-amber" : ""}`} onClick={() => setSel(i)}>
          <div className="flex justify-between">
            <div><b>#{o.id}</b> {o.side.toUpperCase()} {o.ticker} {o.notional ? usd(o.notional) : `qty ${o.qty?.toFixed(4)}`}
              {o.tranches ? ` · ${o.tranches} tranches` : ""} · fill {o.fill_date} · {o.rule_id ?? `intent ${o.intent_id}`}</div>
            <div className="flex gap-2">
              <button className="btn-g" onClick={() => void act("approve", o.id)}>approve</button>
              <button className="btn-r" onClick={() => void act("reject", o.id)}>reject</button>
            </div>
          </div>
          <div className="text-term-dim">{o.reason}</div>
          {o.thesis && <div className="mt-1">Thesis: “{o.thesis}” {o.memo_id && <span className="text-term-dim">(memo #{o.memo_id})</span>}</div>}
          <div className="h mt-2">Rule trace</div>
          {o.trace.map((t, j) => (
            <div key={j}><b>{t.rule_id}</b> <span className={t.decision === "pass" ? "up" : t.decision === "block" ? "down" : ""}>{t.decision}</span>{" "}
              <span className="text-term-dim">{t.reason}</span></div>
          ))}
        </div>
      ))}
    </div>
  );
}

type Ev = { id: number; date: string; rule_id: string; ticker: string | null; decision: string; reason: string; inputs_json: unknown; trace_id: string | null };

export function RuleLog() {
  const [rule, setRule] = useState("");
  const q = useApi<Ev[]>("events", `/events?limit=500${rule ? `&rule_id=${rule}` : ""}`);
  const [open, setOpen] = useState<number | null>(null);
  return (
    <div className="panel">
      <div className="flex gap-2 mb-2 items-center">
        <span className="h mb-0">Filter rule</span>
        <input aria-label="rule filter" value={rule} placeholder="R10" onChange={(e) => setRule(e.target.value.toUpperCase())} />
      </div>
      <table className="t">
        <thead><tr><th>Date</th><th>Rule</th><th>Ticker</th><th>Decision</th><th>Reason</th><th>Trace</th></tr></thead>
        <tbody>
          {(q.data ?? []).map((e) => (
            <>
              <tr key={e.id} onClick={() => setOpen(open === e.id ? null : e.id)} className="cursor-pointer">
                <td>{e.date}</td><td>{e.rule_id}</td><td>{e.ticker}</td>
                <td className={e.decision === "block" ? "down" : e.decision === "fire" ? "up" : ""}>{e.decision}</td>
                <td>{e.reason}</td><td className="text-term-dim">{e.trace_id?.slice(0, 8) ?? ""}</td>
              </tr>
              {open === e.id && <tr key={`${e.id}-i`}><td colSpan={6}><pre>{JSON.stringify(e.inputs_json, null, 2)}</pre></td></tr>}
            </>
          ))}
        </tbody>
      </table>
    </div>
  );
}

type RuleSpec = { id: string; name: string; kind: string; applies_to: string; enabled: boolean; params: Record<string, unknown> };

export function Rules() {
  const r = useApi<{ hash: string; markdown: string; rules: RuleSpec[] }>("rules", "/rules");
  const c = useApi<{ markdown: string }>("changelog", "/rules/changelog");
  return (
    <div className="grid md:grid-cols-2 gap-3">
      <div className="panel"><div className="h">rules.md (plain English, source of truth)</div><pre>{r.data?.markdown}</pre></div>
      <div className="panel">
        <div className="h">Compiled rules.yaml · hash {r.data?.hash}</div>
        <table className="t"><thead><tr><th>ID</th><th>Name</th><th>Kind</th><th>On</th><th>Params</th></tr></thead>
          <tbody>{(r.data?.rules ?? []).map((x) => (
            <tr key={x.id}><td>{x.id}</td><td>{x.name}</td><td>{x.kind}</td><td>{x.enabled ? "yes" : "no"}</td>
              <td className="text-term-dim">{JSON.stringify(x.params)}</td></tr>
          ))}</tbody>
        </table>
      </div>
      <div className="panel md:col-span-2"><div className="h">Changelog</div><pre>{c.data?.markdown}</pre></div>
    </div>
  );
}
