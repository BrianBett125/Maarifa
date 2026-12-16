"""Machine-readable metadata for public pages only."""

from xml.sax.saxutils import escape

from django.http import HttpResponse
from django.urls import reverse


def robots_txt(request):
    sitemap = request.build_absolute_uri(reverse('learning_logs:sitemap'))
    body = '\n'.join((
        'User-agent: *',
        'Allow: /',
        'Disallow: /topics/',
        'Disallow: /settings/',
        'Disallow: /entries/',
        f'Sitemap: {sitemap}',
        '',
    ))
    return HttpResponse(body, content_type='text/plain; charset=utf-8')


def sitemap_xml(request):
    public_names = (
        'learning_logs:index',
        'accounts:register',
        'accounts:login',
        'accounts:password_reset',
    )
    locations = ''.join(
        f'<url><loc>{escape(request.build_absolute_uri(reverse(name)))}</loc></url>'
        for name in public_names
    )
    return HttpResponse(
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
        f'{locations}</urlset>',
        content_type='application/xml; charset=utf-8',
    )
