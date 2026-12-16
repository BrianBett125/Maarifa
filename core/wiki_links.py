"""Inline ``[[e:id|label]]`` and ``[[t:id|label]]`` Markdown links."""

from html import escape
import xml.etree.ElementTree as etree

import markdown
from django.utils.translation import gettext as _
from markdown.inlinepatterns import InlineProcessor


class WikiLinkProcessor(InlineProcessor):
    def __init__(self, pattern, resolver):
        super().__init__(pattern)
        self.resolver = resolver

    def handleMatch(self, match, data):
        kind, object_id, label = match.groups()
        label = label or self.resolver.default_label(kind, int(object_id))
        href = self.resolver(kind, int(object_id), label)
        label = escape(label, quote=False)
        if href:
            element = etree.Element('a', {'href': href, 'class': 'mf-wiki-link'})
            element.text = label
        else:
            element = etree.Element(
                'span',
                {'class': 'mf-broken-link', 'title': _('Linked note unavailable')},
            )
            element.text = label
            cue = etree.SubElement(element, 'span', {'class': 'visually-hidden'})
            cue.text = _(' (unavailable)')
        return element, match.start(0), match.end(0)


class WikiLinkExtension(markdown.Extension):
    def __init__(self, resolver):
        super().__init__()
        self.resolver = resolver

    def extendMarkdown(self, md):
        md.inlinePatterns.register(
            WikiLinkProcessor(r'\[\[([et]):(\d+)(?:\|([^\]\n]*))?\]\]', self.resolver),
            'maarifa-wiki-link',
            175,
        )
