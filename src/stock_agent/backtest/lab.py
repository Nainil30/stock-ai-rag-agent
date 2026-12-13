"""Backtest lab: runs, baseline comparison, ablation, walk-forward, sensitivity, regimes, after-tax
and factor analysis (SPEC §13, addendum C). Used by the CLI, the API and the rule-tuning copilot.
"""

from __future__ import annotations

import itertools
import json
import math
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import pandas as pd

from stock_agent.analytics import metrics as m
from stock_agent.analytics.aftertax import after_tax_nav, harvested_loss_value
from stock_agent.analytics.bootstrap import metric_cis, paired_diff_cis, significant
from stock_agent.analytics.factors import factor_regression
from stock_agent.backtest.runner import (
    BacktestResult,
    PlaceholderMemos,
    baseline_rules,
    filled_orders,
    run_backtest,
)
from stock_agent.config import PortfolioConfig
from stock_agent.data.calendars import TradingCalendar
from stock_agent.data.market import MarketData
from stock_agent.data.warehouse import Warehouse
from stock_agent.portfolio.tax import TaxRates
from stock_agent.rules.context import Blackouts, MemoProvider
from stock_agent.rules.schema import RuleSet

IS_WINDOW = (date(2015, 1, 1), date(2020, 12, 31))
OOS_WINDOW = (date(2021, 1, 1), date(2025, 12, 31))
FULL_WINDOW = (date(2015, 1, 1), date(2025, 12, 31))
GRIDS: dict[str, tuple[tuple[str, str, list[float]], tuple[str, str, list[float]]]] = {
    "stop_x_dip": (
        ("R10", "drawdown", [0.15, 0.20, 0.25, 0.30, 0.35]),
        ("R02", "threshold", [-0.03, -0.05, -0.07, -0.10]),
    ),
    "trim_x_tech": (
        ("R03", "multiple", [2.0, 2.5, 3.0, 4.0]),
        ("R07", "target", [0.25, 0.30, 0.35]),
    ),
}


@dataclass
class Analysis:
    result: BacktestResult
    returns: pd.Series
    after_tax_returns: pd.Series
    headline: dict[str, float]
    cis: dict[str, tuple[float, float, float]]
    extra: dict[str, Any] = field(default_factory=dict)


class Lab:
    def __init__(
        self,
        market: MarketData,
        calendar: TradingCalendar,
        blackouts: Blackouts,
        cfg: PortfolioConfig,
        rules: RuleSet,
        universe: list[str],
        *,
        memos: MemoProvider | None = None,
        regimes: dict[str, tuple[date, date]] | None = None,
        reps: int = 2000,
        workers: int = 1,
    ) -> None:
        self.market = market
        self.calendar = calendar
        self.blackouts = blackouts
        self.cfg = cfg
        self.rules = rules
        self.universe = universe
        self.memos = memos if memos is not None else PlaceholderMemos()
        self.regimes = regimes or {}
        self.reps = reps
        self.workers = workers
        self.rates = TaxRates(
            cfg.tax.short_term_rate, cfg.tax.long_term_rate, cfg.tax.ordinary_loss_offset_cap
        )
        self._cache: dict[tuple[str, date, date], BacktestResult] = {}

    # ------------------------------------------------------------------ series
    def window(self, name: str) -> tuple[date, date]:
        return {"is": IS_WINDOW, "oos": OOS_WINDOW, "full": FULL_WINDOW}[name]

    def rf(self) -> pd.Series:
        return pd.Series(self.market.rf)

    def benchmark_returns(self, start: date, end: date) -> pd.Series:
        t = self.cfg.benchmark
        closes = self.market.closes(t, end)
        closes = closes[closes.index >= start]
        divs = pd.Series({d: self.market.dividend(t, d) for d in closes.index})
        return m.total_return_series(closes, divs)

    # ------------------------------------------------------------------ runs
    def run(
        self, rules: RuleSet, start: date, end: date, label: str = "", intents: bool = True
    ) -> BacktestResult:
        key = (rules.hash() + ("" if intents else ":no-intents"), start, end)
        if key not in self._cache:
            self._cache[key] = run_backtest(
                market=self.market,
                calendar=self.calendar,
                blackouts=self.blackouts,
                cfg=self.cfg,
                rules=rules,
                universe=self.universe if intents else [],
                start=start,
                end=end,
                memos=self.memos,
                label=label,
            )
        return self._cache[key]

    def baseline(self, start: date, end: date) -> BacktestResult:
        """Same deposits, monthly index buys only, no intents, no other rules."""
        return self.run(baseline_rules(self.rules), start, end, "baseline", intents=False)

    def runs(self, jobs: list[tuple[RuleSet, date, date, str]]) -> list[BacktestResult]:
        if self.workers <= 1:
            return [self.run(*j) for j in jobs]
        with ThreadPoolExecutor(self.workers) as ex:
            return list(ex.map(lambda j: self.run(*j), jobs))

    def analyze(self, res: BacktestResult, with_cis: bool = True) -> Analysis:
        r = m.daily_twr_returns(res.nav_series, res.flow_series)
        at_nav, tax_years = after_tax_nav(res.nav_series, res.state, self.rates)
        r_at = m.daily_twr_returns(at_nav, res.flow_series)
        bench = self.benchmark_returns(res.start, res.end)
        head = m.headline(r, self.rf(), bench)
        head["mwr"] = m.mwr(res.nav_series, res.flow_series)
        head["after_tax_twr_ann"] = m.twr_annualized(r_at)
        head["final_nav"] = float(res.nav_series.iloc[-1])
        head["after_tax_final_nav"] = float(at_nav.iloc[-1])
        head["total_deposits"] = float(res.flow_series.sum())
        sells = [o for o in filled_orders(res.state) if o.side == "sell"]
        by_year: dict[int, float] = {}
        for o in sells:
            by_year[o.fill_date.year] = by_year.get(o.fill_date.year, 0.0) + (o.notional or 0.0)
        nav_df = res.nav.assign(year=[d.year for d in res.nav["date"]])
        avg_nav = nav_df.groupby("year")["nav"].mean().to_dict()
        head["turnover"] = m.turnover(by_year, {int(str(k)): float(v) for k, v in avg_nav.items()})
        cis = metric_cis(r, self.rf(), reps=self.reps) if with_cis else {}
        extra = {
            "tax_years": [vars(t) for t in tax_years],
            "harvest": harvested_loss_value(res.state, self.rates),
            "rule_activity": res.activity,
            "intents": res.intents,
            "placeholder_memos": res.placeholders,
            "orders_filled": len(filled_orders(res.state)),
        }
        return Analysis(res, r, r_at, head, cis, extra)

    def compare(self, a: Analysis, b: Analysis) -> dict[str, tuple[float, float, float]]:
        return paired_diff_cis(a.returns, b.returns, self.rf(), reps=self.reps)

    # ------------------------------------------------------------------ studies
    def ablation(self, window: str = "full", rule_ids: list[str] | None = None) -> pd.DataFrame:
        start, end = self.window(window)
        base = self.analyze(self.run(self.rules, start, end, "current"), with_cis=False)
        ids = rule_ids or [r.id for r in self.rules.rules if r.ablatable and r.enabled]
        jobs = [(self.rules.with_disabled(rid), start, end, f"no-{rid}") for rid in ids]
        rows = []
        for rid, res in zip(ids, self.runs(jobs), strict=True):
            a = self.analyze(res, with_cis=False)
            # effect of the rule = current − without rule
            d = paired_diff_cis(base.returns, a.returns, self.rf(), reps=self.reps)
            d_at = paired_diff_cis(
                base.after_tax_returns, a.after_tax_returns, self.rf(), reps=self.reps
            )
            rows.append(
                {
                    "rule_id": rid,
                    "d_twr_ann": d["twr_ann"][0],
                    "d_twr_ann_lo": d["twr_ann"][1],
                    "d_twr_ann_hi": d["twr_ann"][2],
                    "d_sharpe": d["sharpe"][0],
                    "d_sharpe_lo": d["sharpe"][1],
                    "d_sharpe_hi": d["sharpe"][2],
                    "d_max_dd": d["max_drawdown"][0],
                    "d_max_dd_lo": d["max_drawdown"][1],
                    "d_max_dd_hi": d["max_drawdown"][2],
                    "d_after_tax_twr_ann": d_at["twr_ann"][0],
                    "d_after_tax_lo": d_at["twr_ann"][1],
                    "d_after_tax_hi": d_at["twr_ann"][2],
                    "sharpe_significant": significant(d["sharpe"]),
                }
            )
        return pd.DataFrame(rows)

    def sensitivity(self, grid: str, window: str = "is") -> pd.DataFrame:
        (r1, p1, v1), (r2, p2, v2) = GRIDS[grid]
        start, end = self.window(window)
        combos = list(itertools.product(v1, v2))
        jobs = []
        for a, b in combos:
            rules = self.rules.with_params(r1, **{p1: a}).with_params(r2, **{p2: b})
            jobs.append((rules, start, end, f"{grid}"))
        rows = []
        for (a, b), res in zip(combos, self.runs(jobs), strict=True):
            r = m.daily_twr_returns(res.nav_series, res.flow_series)
            rows.append(
                {
                    f"{r1}.{p1}": a,
                    f"{r2}.{p2}": b,
                    "sharpe": m.sharpe(r, self.rf()),
                    "twr_ann": m.twr_annualized(r),
                }
            )
        return pd.DataFrame(rows)

    def walkforward(self, grid: str = "stop_x_dip") -> dict[str, Any]:
        """Pick the in-sample best Sharpe on the grid, evaluate it once out of sample."""
        table = self.sensitivity(grid, "is")
        best = table.sort_values("sharpe", ascending=False).iloc[0]
        (r1, p1, _), (r2, p2, _) = GRIDS[grid]
        chosen = self.rules.with_params(r1, **{p1: float(best[f"{r1}.{p1}"])}).with_params(
            r2, **{p2: float(best[f"{r2}.{p2}"])}
        )
        out: dict[str, Any] = {
            "grid": grid,
            "chosen": {
                f"{r1}.{p1}": float(best[f"{r1}.{p1}"]),
                f"{r2}.{p2}": float(best[f"{r2}.{p2}"]),
            },
        }
        for name in ("is", "oos"):
            s, e = self.window(name)
            cur = self.analyze(self.run(self.rules, s, e, f"current-{name}"))
            cho = self.analyze(self.run(chosen, s, e, f"chosen-{name}"))
            out[name] = {
                "current": cur.headline,
                "chosen": cho.headline,
                "diff_ci": self.compare(cho, cur),
            }
        out["caveat"] = (
            f"{len(table)} parameter combinations were tried in-sample; the OOS "
            "result is the only unbiased estimate (multiple testing)."
        )
        return out

    def regime_table(self, analyses: dict[str, Analysis]) -> pd.DataFrame:
        rows = []
        for name, (s, e) in self.regimes.items():
            for label, a in analyses.items():
                r = a.returns[(a.returns.index >= s) & (a.returns.index <= e)]
                if len(r) < 5:
                    continue
                h = m.headline(r, self.rf())
                rows.append({"regime": name, "series": label, "start": s, "end": e, **h})
            b = self.benchmark_returns(s, e)
            if len(b) >= 5:
                rows.append(
                    {
                        "regime": name,
                        "series": self.cfg.benchmark,
                        "start": s,
                        "end": e,
                        **m.headline(b, self.rf()),
                    }
                )
        return pd.DataFrame(rows)

    def factors(self, a: Analysis) -> dict[str, Any] | None:
        return factor_regression(a.returns, self.market.factors)


# ---------------------------------------------------------------------- report
def _plot(path: Path, fn: Callable[[Any], None]) -> None:
    import matplotlib  # noqa: PLC0415

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt  # noqa: PLC0415

    fig, ax = plt.subplots(figsize=(9, 4.5))
    fn(ax)
    fig.tight_layout()
    fig.savefig(path, dpi=110)
    plt.close(fig)


def _fmt(v: float, pct: bool = True) -> str:
    if math.isnan(v):
        return "n/a"
    return f"{v:+.2%}" if pct else f"{v:.2f}"


PCT = {
    "twr",
    "twr_ann",
    "volatility",
    "max_drawdown",
    "var95",
    "cvar95",
    "mwr",
    "after_tax_twr_ann",
    "tracking_error",
    "turnover",
}


def write_report(
    out_dir: Path,
    lab: Lab,
    current: Analysis,
    baseline: Analysis,
    *,
    command: str,
    ablation: pd.DataFrame | None = None,
    sensitivity: dict[str, pd.DataFrame] | None = None,
    walkforward: dict[str, Any] | None = None,
    warehouse: Warehouse | None = None,
) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    diff = lab.compare(current, baseline)
    regimes = lab.regime_table({"rules": current, "baseline": baseline})
    factors = lab.factors(current)
    res = current.result

    def eq(ax: Any) -> None:
        ax.plot(list(res.nav["date"]), res.nav["nav"], label="rules")
        ax.plot(
            list(baseline.result.nav["date"]),
            baseline.result.nav["nav"],
            label="baseline (R01 only)",
        )
        dep = res.nav["flows"].cumsum() + lab.cfg.starting_cash
        ax.plot(list(res.nav["date"]), dep, label="cash in (deposits)", linestyle="--", alpha=0.6)
        ax.set_title("NAV: rules vs baseline")
        ax.legend()

    def dd(ax: Any) -> None:
        for label, a in (("rules", current), ("baseline", baseline)):
            uw = m.underwater(a.returns)
            ax.fill_between(list(uw.index), uw.to_numpy(), 0, alpha=0.4, label=label)
        ax.set_title("Underwater (drawdown of TWR index)")
        ax.legend()

    def rs(ax: Any) -> None:
        for label, a in (("rules", current), ("baseline", baseline)):
            s = m.rolling_sharpe(a.returns, lab.rf())
            ax.plot(list(s.index), s.to_numpy(), label=label)
        ax.axhline(0, color="grey", linewidth=0.8)
        ax.set_title("Rolling 12-month Sharpe")
        ax.legend()

    _plot(out_dir / "equity_vs_baseline.png", eq)
    _plot(out_dir / "drawdown.png", dd)
    _plot(out_dir / "rolling_sharpe.png", rs)
    regimes.to_csv(out_dir / "regimes.csv", index=False)
    activity = pd.DataFrame([{"rule_id": k, **v} for k, v in sorted(res.activity.items())]).fillna(
        0
    )
    activity.to_csv(out_dir / "rule_activity.csv", index=False)
    if ablation is not None and len(ablation):
        ablation.to_csv(out_dir / "ablation.csv", index=False)

        def ab(ax: Any) -> None:
            y = range(len(ablation))
            ax.barh(
                list(y),
                ablation["d_sharpe"],
                xerr=[
                    ablation["d_sharpe"] - ablation["d_sharpe_lo"],
                    ablation["d_sharpe_hi"] - ablation["d_sharpe"],
                ],
                alpha=0.8,
            )
            ax.set_yticks(list(y))
            ax.set_yticklabels(ablation["rule_id"])
            ax.axvline(0, color="grey", linewidth=0.8)
            ax.set_title("Rule effect on Sharpe (current − without rule), 95% CI")

        _plot(out_dir / "ablation.png", ab)
    for name, table in (sensitivity or {}).items():
        table.to_csv(out_dir / f"sensitivity_{name}.csv", index=False)
        c1, c2 = table.columns[0], table.columns[1]
        for metric in ("sharpe", "twr_ann"):
            pivot = table.pivot(index=c1, columns=c2, values=metric)

            def hm(
                ax: Any,
                pivot: pd.DataFrame = pivot,
                metric: str = metric,
                c1: str = c1,
                c2: str = c2,
                name: str = name,
            ) -> None:
                im = ax.imshow(pivot.to_numpy(), cmap="viridis", aspect="auto")
                ax.set_xticks(range(len(pivot.columns)))
                ax.set_xticklabels([f"{v:g}" for v in pivot.columns])
                ax.set_yticks(range(len(pivot.index)))
                ax.set_yticklabels([f"{v:g}" for v in pivot.index])
                ax.set_xlabel(c2)
                ax.set_ylabel(c1)
                for i in range(pivot.shape[0]):
                    for j in range(pivot.shape[1]):
                        ax.text(
                            j,
                            i,
                            f"{float(pivot.to_numpy()[i, j]):.2f}",
                            ha="center",
                            va="center",
                            color="white",
                            fontsize=8,
                        )
                ax.figure.colorbar(im, ax=ax)
                ax.set_title(f"In-sample {metric}: {name}")

            _plot(out_dir / f"sensitivity_{name}_{metric}.png", hm)

    metrics_json = {
        "run_id": res.run_id,
        "start": res.start.isoformat(),
        "end": res.end.isoformat(),
        "rules_hash": res.rules_hash,
        "command": command,
        "rules": current.headline,
        "rules_ci": current.cis,
        "baseline": baseline.headline,
        "baseline_ci": baseline.cis,
        "diff_vs_baseline_ci": diff,
        "factors": factors,
        "extra": current.extra,
        "walkforward": walkforward,
        "generated_at": datetime.now(UTC).isoformat(),
    }
    (out_dir / "metrics.json").write_text(
        json.dumps(metrics_json, indent=2, default=str), encoding="utf-8"
    )
    lines = [
        f"# Backtest {res.run_id}",
        "",
        f"Window {res.start} → {res.end}. Command: `{command}`.",
        f"Universe: {', '.join(lab.universe)}. Intents: {res.intents} ($500 each, quarterly round-robin).",
        "",
        f"## Headline (95% stationary-bootstrap CIs, block 20, {lab.reps:,} resamples)",
        "",
        "| metric | rules | 95% CI | baseline | Δ (rules − baseline) | Δ 95% CI |",
        "|---|---|---|---|---|---|",
    ]
    for k in ("twr_ann", "volatility", "sharpe", "sortino", "max_drawdown", "calmar", "cvar95"):
        pct = k in PCT
        p, lo, hi = current.cis.get(k, (current.headline.get(k, float("nan")),) * 3)
        dp, dlo, dhi = diff.get(k, (float("nan"),) * 3)
        lines.append(
            f"| {k} | {_fmt(p, pct)} | [{_fmt(lo, pct)}, {_fmt(hi, pct)}] | "
            f"{_fmt(baseline.headline.get(k, float('nan')), pct)} | {_fmt(dp, pct)} | "
            f"[{_fmt(dlo, pct)}, {_fmt(dhi, pct)}]{' *' if significant((dp, dlo, dhi)) else ''} |"
        )
    lines += ["", "| other | rules | baseline |", "|---|---|---|"]
    for k in (
        "mwr",
        "after_tax_twr_ann",
        "beta",
        "tracking_error",
        "information_ratio",
        "turnover",
        "final_nav",
        "after_tax_final_nav",
        "total_deposits",
    ):
        pct = k in PCT
        a = current.headline.get(k, float("nan"))
        b = baseline.headline.get(k, float("nan"))
        fa = f"${a:,.0f}" if "nav" in k or "deposits" in k else _fmt(a, pct)
        fb = f"${b:,.0f}" if "nav" in k or "deposits" in k else _fmt(b, pct)
        lines.append(f"| {k} | {fa} | {fb} |")
    lines += [
        "",
        "`*` = 95% CI excludes 0.",
        "",
        "## Regimes",
        "",
        regimes.round(4).to_markdown(index=False) if len(regimes) else "_no regime overlaps_",
        "",
        "## Rule activity",
        "",
        activity.to_markdown(index=False),
    ]
    harvest = current.extra["harvest"]
    lines += [
        "",
        "## After tax",
        "",
        f"Harvested losses: ST ${harvest['harvested_st_loss']:,.0f}, LT "
        f"${harvest['harvested_lt_loss']:,.0f} → estimated tax value "
        f"${harvest['estimated_tax_value']:,.0f} ({int(harvest['harvest_sales'])} sales).",
    ]
    if ablation is not None and len(ablation):
        lines += [
            "",
            "## Ablation (effect of each rule = current − without it)",
            "",
            ablation.round(4).to_markdown(index=False),
        ]
    if walkforward:
        lines += [
            "",
            "## Walk-forward",
            "",
            f"Chosen in-sample: `{walkforward['chosen']}`.",
            walkforward["caveat"],
        ]
    if factors:
        lines += [
            "",
            "## Fama-French 5 + momentum (Newey-West, 5 lags)",
            "",
            f"alpha {factors['alpha_ann']:+.2%}/yr (t={factors['alpha_t']:.2f}), "
            f"R² {factors['r2']:.2f}, betas "
            + ", ".join(f"{k} {v:.2f}" for k, v in factors["betas"].items()),
        ]
    if res.placeholders:
        lines += [
            "",
            f"_R18 used placeholder memos ({sum(res.placeholders.values())} lookups, "
            "`--no-llm`); not a reported run._",
        ]
    lines += [
        "",
        "![equity](equity_vs_baseline.png)",
        "![drawdown](drawdown.png)",
        "![rolling sharpe](rolling_sharpe.png)",
    ]
    (out_dir / "summary.md").write_text("\n".join(lines) + "\n", encoding="utf-8")

    if warehouse is not None:
        persist(warehouse, current, baseline, command)
    return out_dir / "summary.md"


def persist(wh: Warehouse, current: Analysis, baseline: Analysis, command: str) -> None:
    for a, profile in ((current, "backtest"), (baseline, "baseline")):
        r = a.result
        wh.upsert(
            "backtest_runs",
            pd.DataFrame(
                [
                    {
                        "run_id": r.run_id,
                        "created_at": datetime.now(UTC).replace(tzinfo=None),
                        "config_hash": "",
                        "rules_hash": r.rules_hash,
                        "start": r.start,
                        "end": r.end,
                        "profile": profile,
                        "notes": command,
                    }
                ]
            ),
        )
        idx = m.index_from_returns(a.returns)
        daily = r.nav.assign(run_id=r.run_id, twr_index=[1.0, *idx.tolist()], after_tax_nav=None)
        wh.upsert("backtest_daily", daily)
        wh.upsert(
            "backtest_metrics",
            pd.DataFrame(
                [
                    {
                        "run_id": r.run_id,
                        "metric": k,
                        "value": v,
                        "ci_low": a.cis.get(k, (None, None, None))[1],
                        "ci_high": a.cis.get(k, (None, None, None))[2],
                    }
                    for k, v in a.headline.items()
                ]
            ),
        )
