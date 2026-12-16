# G1.7 query budget evidence

Measured on the local PostgreSQL test database with `evals/database/test_g17_query_budgets.py`. The eval seeded 100 topics and 10,000 entries, trashed 10 topics and their 1,000 entries, warmed the relevant pages, then measured 30 requests per page. The p95 uses the nearest-rank 95th sample.

| Page | Target | Measured p95 |
|---|---:|---:|
| Topics | < 150 ms | 57.2 ms |
| Topic detail | < 200 ms | 52.1 ms |
| Search page | < 300 ms | 136.0 ms |

`EXPLAIN (ANALYZE, BUFFERS)` on the topic trash query scanned 100 rows in 0.041 ms; the planner correctly preferred a sequential scan, so no topic-trash index was added. The entry trash query selected `entry_trash_topic_date_idx`, scanning the 1,000 matching entry rows through a bitmap index scan in 1.221 ms. This is the index added by G1.7.

## Topic trash

```text
Sort  (cost=3.42..3.44 rows=10 width=77) (actual time=0.028..0.029 rows=10 loops=1)
  Sort Key: deleted_at DESC, id DESC
  Sort Method: quicksort  Memory: 26kB
  Buffers: shared hit=2
  ->  Seq Scan on learning_logs_topic  (cost=0.00..3.25 rows=10 width=77) (actual time=0.018..0.020 rows=10 loops=1)
        Filter: ((deleted_at IS NOT NULL) AND (owner_id = 1))
        Rows Removed by Filter: 90
        Buffers: shared hit=2
Planning:
  Buffers: shared hit=68
Planning Time: 0.200 ms
Execution Time: 0.041 ms
```

## Entry trash

```text
Sort  (cost=606.58..609.08 rows=1000 width=357) (actual time=1.120..1.165 rows=1000 loops=1)
  Sort Key: learning_logs_entry.deleted_at DESC, learning_logs_entry.id DESC
  Sort Method: quicksort  Memory: 400kB
  Buffers: shared hit=59
  ->  Hash Join  (cost=38.02..556.75 rows=1000 width=357) (actual time=0.091..0.573 rows=1000 loops=1)
        Hash Cond: (learning_logs_entry.topic_id = learning_logs_topic.id)
        Buffers: shared hit=59
        ->  Bitmap Heap Scan on learning_logs_entry  (cost=33.52..549.52 rows=1000 width=357) (actual time=0.051..0.367 rows=1000 loops=1)
              Recheck Cond: (deleted_at IS NOT NULL)
              Heap Blocks: exact=51
              Buffers: shared hit=57
              ->  Bitmap Index Scan on entry_trash_topic_date_idx  (cost=0.00..33.27 rows=1000 width=0) (actual time=0.040..0.040 rows=1000 loops=1)
                    Buffers: shared hit=6
        ->  Hash  (cost=3.25..3.25 rows=100 width=8) (actual time=0.035..0.036 rows=100 loops=1)
              Buckets: 1024  Batches: 1  Memory Usage: 12kB
              Buffers: shared hit=2
              ->  Seq Scan on learning_logs_topic  (cost=0.00..3.25 rows=100 width=8) (actual time=0.011..0.022 rows=100 loops=1)
                    Filter: (owner_id = 1)
                    Buffers: shared hit=2
Planning:
  Buffers: shared hit=110
Planning Time: 0.436 ms
Execution Time: 1.221 ms
```
