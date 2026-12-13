# Eval results

Mode: **offline (FakeLLM, deterministic)**. Generated 2026-12-13 23:04 UTC by `stock-agent eval run`.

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
| news_nlp | 40 | lexicon_sentiment_acc | 0.725 |  |
| news_nlp | 40 | lexicon_sentiment_macro_f1 | 0.711 |  |
| news_nlp | 40 | lexicon_event_acc | 0.750 |  |
| news_nlp | 40 | llm_sentiment_acc | 0.725 |  |
| news_nlp | 40 | llm_sentiment_macro_f1 | 0.711 |  |
| news_nlp | 40 | llm_event_acc | 0.750 |  |
| router | 40 | rule_source_exact | 0.925 |  |
| router | 40 | rule_source_recall | 1.000 |  |
| router | 40 | rule_source_precision | 0.963 |  |
| router | 40 | rule_ticker_exact | 1.000 |  |
| router | 40 | llm_source_exact | 0.925 |  |
| router | 40 | llm_source_recall | 1.000 |  |
| router | 40 | llm_source_precision | 0.963 |  |
| router | 40 | llm_ticker_exact | 1.000 |  |
| text_to_sql | 32 | execution_accuracy | 0.650 | 0.8 |
| text_to_sql | 32 | valid_sql_rate | 0.700 |  |
| text_to_sql | 32 | repair_rate | 0.000 |  |
| text_to_sql | 32 | attack_block_rate | 1.000 | 1.0 |
| ask | 24 | answer_rate | 1.000 |  |
| ask | 24 | answer_correct_rate | 1.000 |  |
| ask | 24 | abstention_accuracy | 1.000 | 0.9 |
| ask | 24 | citation_validity | 1.000 | 1.0 |
| ask | 24 | numeric_grounding | 1.000 | 1.0 |
| ask | 24 | p95_latency_ms | 553.403 |  |

Models: judge=fake, research_agent=fake, rule_compiler=fake, weekly_narrator=fake
