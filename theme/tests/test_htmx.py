"""Gate tests for shared HTMX rendering and list query normalization."""

from django.test import RequestFactory
import pytest

from theme.htmx import ListQuery, page_queryset, render_page_or_fragment


def test_list_query_whitelists_sort_and_bounds_paging():
    query = ListQuery.parse(
        {
            'sort': 'text__owner',
            'dir': 'sideways',
            'page': '-4',
            'per_page': '10000',
            'q': '  astronomy  ',
            'tag': ' science ',
        },
        sort_keys={'text', 'updated'},
        page_size=20,
        page_size_max=100,
    )
    assert query.sort == ''
    assert query.direction == 'asc'
    assert query.page == 1
    assert query.per_page == 100
    assert query.q == 'astronomy'
    assert query.tag == 'science'


def test_list_query_uses_setting_page_size_and_silently_defaults_invalid_values():
    query = ListQuery.parse(
        {'sort': 'updated', 'dir': 'DESC', 'page': 'bad', 'per_page': '0'},
        sort_keys={'updated'},
        default_direction='asc',
        page_size=37,
        page_size_max=100,
    )
    assert (query.sort, query.direction, query.page, query.per_page) == (
        'updated', 'desc', 1, 37
    )


def test_list_query_preserves_multiple_unique_tag_filters():
    request = RequestFactory().get('/topics/?tag=python&tag=study&tag=python')

    query = ListQuery.parse(request.GET)

    assert query.tag == 'python'
    assert query.tags == ('python', 'study')


@pytest.mark.eval
@pytest.mark.parametrize(
    ('params', 'expected'),
    [
        ({'sort': 'text', 'dir': 'desc', 'page': '3', 'per_page': '50'}, ('text', 'desc', 3, 50)),
        ({'sort': 'text__owner', 'dir': 'desc'}, ('', 'asc', 1, 20)),
        ({'sort': 'updated', 'dir': 'sideways', 'page': '0'}, ('updated', 'desc', 1, 20)),
        ({'per_page': '1000'}, ('', 'asc', 1, 100)),
        ({'per_page': 'invalid', 'q': '  Swahili  '}, ('', 'asc', 1, 20)),
    ],
)
def test_list_query_normalization_eval_corpus(params, expected):
    query = ListQuery.parse(
        params,
        sort_keys={'text', 'updated'},
        default_direction='desc' if params.get('sort') == 'updated' else 'asc',
        page_size=20,
        page_size_max=100,
    )

    assert (query.sort, query.direction, query.page, query.per_page) == expected


def test_page_queryset_clamps_large_page_to_last():
    page, paginator = page_queryset(list(range(45)), page=500, per_page=20)

    assert paginator.num_pages == 3
    assert page.number == 3
    assert list(page.object_list) == list(range(40, 45))


def test_render_page_or_fragment_selects_template_and_varies_on_header(
    test_page_templates,
):
    factory = RequestFactory()
    full = render_page_or_fragment(
        factory.get('/'), 'theme/test_page.html', 'theme/test_fragment.html', {}
    )
    fragment_request = factory.get('/', HTTP_HX_REQUEST='true')
    fragment_request.htmx = True
    fragment = render_page_or_fragment(
        fragment_request,
        'theme/test_page.html',
        'theme/test_fragment.html',
        {},
    )

    assert b'Maarifa design system' in full.content
    assert b'test-fragment' in fragment.content
    assert 'HX-Request' in full.headers['Vary']
    assert 'HX-Request' in fragment.headers['Vary']
