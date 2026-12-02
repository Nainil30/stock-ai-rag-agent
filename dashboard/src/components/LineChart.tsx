import { useEffect, useRef } from "react";
import { createChart, ColorType, type IChartApi, type UTCTimestamp } from "lightweight-charts";

export type Series = { name: string; color: string; points: { date: string; value: number }[] };

const toTime = (d: string) => (Date.parse(d.slice(0, 10) + "T00:00:00Z") / 1000) as UTCTimestamp;

/** TradingView lightweight-charts line chart (one or more series). */
export default function LineChart({ series, height = 260 }: { series: Series[]; height?: number }) {
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!ref.current || typeof window === "undefined" || !("ResizeObserver" in window)) return;
    let chart: IChartApi | null = null;
    try {
      chart = createChart(ref.current, {
        height,
        layout: { background: { type: ColorType.Solid, color: "#000" }, textColor: "#8a8a8a" },
        grid: { vertLines: { color: "#161616" }, horzLines: { color: "#161616" } },
        rightPriceScale: { borderColor: "#262626" },
        timeScale: { borderColor: "#262626" },
        autoSize: true,
      });
      for (const s of series) {
        const line = chart.addLineSeries({ color: s.color, lineWidth: 2, title: s.name });
        const seen = new Set<number>();
        line.setData(
          s.points
            .map((p) => ({ time: toTime(p.date), value: p.value }))
            .filter((p) => (seen.has(p.time) ? false : (seen.add(p.time), true)))
            .sort((a, b) => a.time - b.time),
        );
      }
      chart.timeScale().fitContent();
    } catch {
      /* charts are decorative in non-browser test environments */
    }
    return () => chart?.remove();
  }, [series, height]);
  return (
    <div>
      <div className="flex gap-3 text-[11px] mb-1">
        {series.map((s) => (
          <span key={s.name} style={{ color: s.color }}>■ {s.name}</span>
        ))}
      </div>
      <div ref={ref} style={{ height }} data-testid="chart" />
    </div>
  );
}
