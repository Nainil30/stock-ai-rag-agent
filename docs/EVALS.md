# Eval results

Mode: **offline (FakeLLM, deterministic)**. Generated 2026-12-02 04:21 UTC by `stock-agent eval run`.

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
| thesis | 40 | memo_success | 0.000 |  |
| retrieval | 0 | _skipped: no labelled set or knowledge base_ | | |

Models: judge=fake, research_agent=fake, rule_compiler=fake, weekly_narrator=fake
