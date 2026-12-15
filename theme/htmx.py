"""Shared helpers for progressive HTMX responses and list query state."""

from dataclasses import dataclass

from django.core.paginator import Paginator
from django.shortcuts import render
from django.utils.cache import patch_vary_headers


def render_page_or_fragment(request, page_template, fragment_template, context):
    """Render the page normally and the owning fragment for HTMX requests."""
    template = fragment_template if getattr(request, 'htmx', False) else page_template
    response = render(request, template, context)
    patch_vary_headers(response, ('HX-Request',))
    return response


@dataclass(frozen=True)
class ListQuery:
    """Validated, ORM-safe list query parameters.

    ``sort`` is accepted only when present in the caller's whitelist. The
    helper returns normalized values; callers must map the resulting key to
    ORM expressions instead of passing user input to ``order_by``.
    """

    q: str
    sort: str
    direction: str
    page: int
    per_page: int
    tag: str
    tags: tuple[str, ...] = ()

    @classmethod
    def parse(
        cls,
        params,
        *,
        sort_keys=(),
        default_sort='',
        default_direction='asc',
        page_size=20,
        page_size_max=100,
    ):
        sort = params.get('sort', '')
        valid_sort = sort in sort_keys or sort == default_sort
        if not valid_sort:
            sort = default_sort

        direction = (
            params.get('dir', default_direction).lower()
            if valid_sort
            else default_direction
        )
        if direction not in {'asc', 'desc'}:
            direction = default_direction

        page = _positive_int(params.get('page'), default=1)
        per_page = _positive_int(params.get('per_page'), default=page_size)
        safe_max = max(1, _positive_int(page_size_max, default=100))
        per_page = min(per_page, safe_max)
        default_size = max(1, _positive_int(page_size, default=20))
        per_page = min(per_page, safe_max) if params.get('per_page') else min(default_size, safe_max)

        raw_tags = (
            params.getlist('tag') if hasattr(params, 'getlist')
            else ([params.get('tag')] if params.get('tag') else [])
        )
        tags = tuple(dict.fromkeys(value.strip() for value in raw_tags if value.strip()))

        return cls(
            q=params.get('q', '').strip(),
            sort=sort,
            direction=direction,
            page=page,
            per_page=per_page,
            tag=tags[0] if tags else '',
            tags=tags,
        )


def _positive_int(value, *, default):
    try:
        parsed = int(value)
    except (TypeError, ValueError):
        return default
    return parsed if parsed > 0 else default


def page_queryset(queryset, page, per_page):
    """Return a page, clamping positive out-of-range requests to the last page."""
    paginator = Paginator(queryset, per_page)
    try:
        requested_page = int(page)
    except (TypeError, ValueError):
        requested_page = 1
    if requested_page < 1:
        requested_page = 1
    return paginator.get_page(min(requested_page, paginator.num_pages or 1)), paginator
