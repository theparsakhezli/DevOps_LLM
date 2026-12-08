# Retrieval evaluation (retrieval-v0.jsonl)

85 questions · document-level relevance

| config | hit@1 | hit@5 | hit@10 | MRR@10 | p50 ms | p95 ms |
|---|---|---|---|---|---|---|
| bm25 | 0.49 | 0.80 | 0.87 | 0.616 | 43 | 85 |
| dense | 0.65 | 0.92 | 0.95 | 0.758 | 15 | 32 |
| hybrid | 0.66 | 0.95 | 0.96 | 0.778 | 73 | 130 |

## hit@5 by category

| category | n | bm25 | dense | hybrid |
|---|---|---|---|---|
| database | 9 | 0.89 | 0.89 | 0.89 |
| docker | 12 | 0.92 | 1.00 | 1.00 |
| git | 1 | 1.00 | 1.00 | 1.00 |
| iac | 4 | 1.00 | 0.75 | 0.75 |
| kubernetes | 17 | 0.94 | 0.94 | 1.00 |
| linux | 18 | 0.56 | 0.94 | 1.00 |
| networking | 8 | 0.75 | 0.88 | 0.88 |
| observability | 4 | 1.00 | 1.00 | 1.00 |
| security | 11 | 0.73 | 0.91 | 1.00 |
| troubleshooting | 1 | 0.00 | 0.00 | 0.00 |

## Misses at k=10 (hybrid)

- `ssh-004` forward a local port to a database behind a bastion host
- `pg-006` find long running queries and cancel them
- `tofu-001` preview infrastructure changes before applying them
