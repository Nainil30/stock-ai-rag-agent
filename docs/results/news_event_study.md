# News sentiment event study

Command: `STOCK_AGENT_PROFILE=backtest stock-agent news sync --universe --start 2018-01-01 --end 2025-12-31 && STOCK_AGENT_PROFILE=backtest stock-agent news study --start 2018-01-01 --end 2025-12-31 --out docs/results/news_event_study.json` (44,396 headlines: Google News RSS monthly windows + Wikipedia Current Events; prices from the backtest warehouse)

19720 ticker-days with news, 21 tickers, 2018-01-02 to 2025-12-31. Reaction = excess return vs SPY on the day the news became available; drift = excess return over the next 1/5/20 trading days. Buckets: sentiment > +0.15 positive, < -0.15 negative. 95% CIs from a bootstrap that resamples dates (stocks co-move on the same day).

| measure | positive − negative spread | 95% CI | Spearman ρ | 95% CI |
|---|---|---|---|---|
| reaction | +47.1 bp | [+35.5 bp, +58.8 bp] | +0.050 | [+0.036, +0.066] |
| drift_1d | +7.2 bp | [-3.7 bp, +17.4 bp] | +0.006 | [-0.009, +0.021] |
| drift_5d | -1.3 bp | [-25.2 bp, +20.7 bp] | +0.003 | [-0.010, +0.018] |
| drift_20d | -13.2 bp | [-57.3 bp, +32.0 bp] | -0.004 | [-0.018, +0.012] |

Bucket sizes: {'neutral': 14651, 'positive': 2844, 'negative': 2225}. Mean excess return by bucket: {'reaction': {'negative': -0.00211, 'neutral': -0.00019, 'positive': 0.00259}, 'drift_1d': {'negative': -0.00056, 'neutral': -3e-05, 'positive': 0.00016}}.

Mean |reaction| on high-attention days (attention z > 2): 0.01467 vs other news days: 0.00992.

A CI that excludes 0 means the association is unlikely to be chance *in this sample*; it is not a trading strategy (costs, capacity and multiple testing are not modelled).
