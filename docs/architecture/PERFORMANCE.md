# Performance

How queries are kept cheap. The numbers behind the original optimisation work (December 2025)
were estimates and are no longer listed; git history has them.

## Indexes

The models are the source of truth: `Meta.indexes` and `db_index=True` in `app/my_practice/models/`.
They cover what the app filters and sorts by: invoice status, dates and client, session date and
client, expense and withdrawal dates, and the per-practice status columns of tasks, bank
transactions and calendar events. Add one when a new list or report filters on a column that has none.

To see which are used:

```sql
SELECT relname, indexrelname, idx_scan, idx_tup_read, idx_tup_fetch
FROM pg_stat_user_indexes
WHERE schemaname = 'public'
ORDER BY idx_scan DESC;
```

## Avoiding N+1 queries

- `select_related("client")` for every foreign key a loop or template reads.
- `prefetch_related` for reverse relations, with a nested `Prefetch(..., queryset=...)` when the
  children need their own `select_related` (the client detail view in `client_views.py` is the example).
- Annotate per-row totals (`Sum`, `Count` with `filter=Q(...)`) instead of querying per row.
  Client revenue has a ready subquery: `RevenueCalculator.get_client_revenue_subquery()`.
- Sum in the database (`aggregate(Sum(...))`) unless the rows are already loaded.
- `.only()` when building maps from a few columns.

`assertNumQueries` pins the count where it matters: compare one row with several, and the number
must stay the same (`test_gebueh.py` does this).
