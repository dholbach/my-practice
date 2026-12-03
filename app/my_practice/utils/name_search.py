"""German full-text search on a person's name, shared by every search box."""

from django.contrib.postgres.search import SearchQuery, SearchRank, SearchVector
from django.db.models import Q, QuerySet


def search_name(
    qs: QuerySet, query: str, *, field: str = "full_name", rank: str = "_rank"
) -> tuple[QuerySet, Q]:
    """Annotate `qs` with a rank for `query` against `field` and return the match test.

    The caller ORs the returned Q with its own `icontains` fields. Matching uses
    the full-text operator (vector @@ query), never `rank > 0`: ts_rank returns
    0.0 only for a single-lexeme query that misses, while any multi-lexeme miss
    (two words, or "kk-9" -> 'kk' & '-9') scores 1e-20, which is > 0, so a rank
    test matched every row. The rank stays in `rank`, for ordering.
    """
    vector = SearchVector(field, config="german")
    search_query = SearchQuery(query, config="german", search_type="plain")
    annotated = qs.alias(_name_search=vector).annotate(**{rank: SearchRank(vector, search_query)})
    return annotated, Q(_name_search=search_query)
