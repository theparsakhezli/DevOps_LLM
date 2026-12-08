# Retrieval evaluation (retrieval-v0.jsonl)

85 questions · document-level relevance

| config | hit@1 | hit@5 | hit@10 | MRR@10 | p50 ms | p95 ms |
|---|---|---|---|---|---|---|
| bm25 | 0.49 | 0.80 | 0.86 | 0.614 | 49 | 103 |
| dense | 0.65 | 0.92 | 0.95 | 0.758 | 17 | 40 |
| hybrid | 0.65 | 0.93 | 0.95 | 0.754 | 67 | 126 |
| hybrid+rerank | 0.61 | 0.89 | 0.95 | 0.730 | 3039 | 4112 |
| hybrid+rerank-short | 0.59 | 0.86 | 0.93 | 0.704 | 2488 | 3461 |

Reranker latency (25 candidates): hybrid+rerank p50 2898 ms / p95 3936 ms, hybrid+rerank-short p50 2349 ms / p95 3296 ms

## hit@5 by category

| category | n | bm25 | dense | hybrid | hybrid+rerank | hybrid+rerank-short |
|---|---|---|---|---|---|---|
| database | 9 | 0.89 | 0.89 | 0.89 | 0.89 | 0.89 |
| docker | 12 | 0.92 | 1.00 | 1.00 | 0.92 | 0.92 |
| git | 1 | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 |
| iac | 4 | 1.00 | 0.75 | 0.75 | 1.00 | 1.00 |
| kubernetes | 17 | 0.94 | 0.94 | 1.00 | 1.00 | 0.94 |
| linux | 18 | 0.56 | 0.94 | 0.89 | 0.78 | 0.72 |
| networking | 8 | 0.75 | 0.88 | 0.88 | 0.75 | 0.62 |
| observability | 4 | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 |
| security | 11 | 0.73 | 0.91 | 1.00 | 1.00 | 1.00 |
| troubleshooting | 1 | 0.00 | 0.00 | 0.00 | 0.00 | 0.00 |

## Misses at k=10 (hybrid+rerank-short)

- `cmd-003` which directories are using the most disk space
- `cmd-005` extract a .tar.gz archive into a specific directory
- `cmd-009` make a script executable for its owner only
- `cmd-015` send a POST request with a JSON body from the command line
- `ssh-004` forward a local port to a database behind a bastion host
- `pg-006` find long running queries and cancel them
