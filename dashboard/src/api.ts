import { useQuery } from "@tanstack/react-query";

export const API = "/api/v1";

export type Json = Record<string, unknown>;

export async function get<T>(path: string): Promise<T> {
  const r = await fetch(API + path);
  if (!r.ok) throw new Error(`${r.status} ${await r.text()}`);
  return r.json() as Promise<T>;
}

export function token(): string | null {
  return localStorage.getItem("apiToken");
}

export async function post<T>(path: string, body: unknown = {}): Promise<T> {
  const headers: Record<string, string> = { "Content-Type": "application/json" };
  const t = token();
  if (t) headers.Authorization = `Bearer ${t}`;
  const r = await fetch(API + path, { method: "POST", headers, body: JSON.stringify(body) });
  if (!r.ok) throw new Error(`${r.status} ${await r.text()}`);
  return r.json() as Promise<T>;
}

/** POST that streams server-sent events (EventSource only supports GET). */
export async function postStream(
  path: string,
  body: unknown,
  onEvent: (event: string, data: string) => void,
): Promise<void> {
  const headers: Record<string, string> = { "Content-Type": "application/json" };
  const t = token();
  if (t) headers.Authorization = `Bearer ${t}`;
  const r = await fetch(API + path, { method: "POST", headers, body: JSON.stringify(body) });
  if (!r.ok || !r.body) throw new Error(`${r.status}`);
  const reader = r.body.getReader();
  const dec = new TextDecoder();
  let buf = "";
  for (;;) {
    const { value, done } = await reader.read();
    if (done) break;
    buf += dec.decode(value, { stream: true }).replace(/\r\n/g, "\n");
    let i: number;
    while ((i = buf.indexOf("\n\n")) >= 0) {
      const chunk = buf.slice(0, i);
      buf = buf.slice(i + 2);
      let ev = "message";
      const data: string[] = [];
      for (const line of chunk.split("\n")) {
        if (line.startsWith("event:")) ev = line.slice(6).trim();
        else if (line.startsWith("data:")) data.push(line.slice(5).trimStart());
      }
      if (data.length) onEvent(ev, data.join("\n"));
    }
  }
}

export const useApi = <T,>(key: string, path: string, refetchMs?: number) =>
  useQuery<T>({ queryKey: [key, path], queryFn: () => get<T>(path), refetchInterval: refetchMs });

export const pct = (v: number | null | undefined, d = 1) =>
  v === null || v === undefined || Number.isNaN(v) ? "n/a" : `${(v * 100).toFixed(d)}%`;
/** Privacy mode (SHOW_AMOUNTS=false on the server): dollar amounts are masked, weights stay. */
let showAmounts = true;
export const setShowAmounts = (v: boolean) => {
  showAmounts = v;
};
export const usd = (v: number | null | undefined) =>
  v === null || v === undefined
    ? "n/a"
    : showAmounts
      ? `$${v.toLocaleString(undefined, { maximumFractionDigits: 2 })}`
      : "$•••";
export const cls = (v: number | null | undefined) => (v === null || v === undefined ? "" : v >= 0 ? "up" : "down");
