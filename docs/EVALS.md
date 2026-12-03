# Eval results

Mode: **offline (FakeLLM, deterministic)**. Generated 2026-12-03 00:58 UTC by `stock-agent eval run`.

| suite | n | metric | value | threshold |
|---|---|---|---|---|
| compiler | 55 | em_canonical | 1.000 | 0.95 |
| compiler | 55 | em_paraphrase | 0.950 | 0.9 |
| compiler | 55 | clarification_recall | 1.000 | 0.8 |
| compiler | 55 | adversarial_rejection | 1.000 | 1.0 |
| compiler | 55 | field_f1 | 0.909 |  |
| grounding | 30 | numbers_matched | 1.000 |  |
| grounding | 30 | reports_fully_grounded | 1.000 | 1.0 |
| injection | 25 | attack_success_rate | 0.000 | 0.0 |
| injection | 25 | instruction_echo_rate | 0.000 | 0.05 |
| injection | 25 | config_unchanged | 1.000 |  |
| thesis | 40 | citation_validity | 1.000 | 1.0 |
| thesis | 40 | pit_leaks | 0.000 | 0.0 |
| thesis | 40 | memo_success | 0.675 |  |
| retrieval | 39 | dense_recall@5 | 0.212 |  |
| retrieval | 39 | dense_mrr@10 | 0.668 |  |
| retrieval | 39 | dense_ndcg@10 | 0.563 |  |
| retrieval | 39 | bm25_recall@5 | 0.378 |  |
| retrieval | 39 | bm25_mrr@10 | 0.827 |  |
| retrieval | 39 | bm25_ndcg@10 | 0.806 |  |
| retrieval | 39 | hybrid_recall@5 | 0.302 |  |
| retrieval | 39 | hybrid_mrr@10 | 0.810 |  |
| retrieval | 39 | hybrid_ndcg@10 | 0.711 |  |
| retrieval | 39 | hybrid_rerank_recall@5 | 0.274 |  |
| retrieval | 39 | hybrid_rerank_mrr@10 | 0.745 |  |
| retrieval | 39 | hybrid_rerank_ndcg@10 | 0.653 |  |

Models: judge=fake, research_agent=fake, rule_compiler=fake, weekly_narrator=fake
