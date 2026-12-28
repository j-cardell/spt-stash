#!/usr/bin/env python3
"""SPT Stash — a mod author's description as HTML that is safe and readable in the app's detail panes."""

import html
from html.parser import HTMLParser

_KEEP = {"p", "b", "strong", "i", "em", "u", "s", "ul", "ol", "li", "blockquote", "pre", "code", "table", "tr", "td", "th", "h4"}
_DROP = {"script", "style", "iframe", "video", "audio", "object", "svg", "button", "select", "textarea"}  # with everything inside


class _Cleaner(HTMLParser):
    """Keeps text structure and web links. Attributes (colors, sizes, handlers) and images are left out."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.out, self.skipping, self.open, self.item_start = [], 0, [], False

    def handle_starttag(self, tag, attrs):
        if tag in _DROP:
            self.skipping += 1
        if self.skipping:
            return
        attrs = dict(attrs)
        if tag in ("br", "hr"):
            self.out.append(f"<{tag}/>")
            return
        if tag == "a":
            url = (attrs.get("href") or "").strip()
            new = f"<a href='{html.escape(url)}'>" if url.lower().startswith(("https://", "http://")) else None
            self.open.append((tag, "</a>" if new else ""))
            self.out.append(new or "")
        elif tag == "p" and any(t == "li" for t, _ in self.open):  # Qt puts a paragraph in a list item on a line of its own
            self.out.append("" if self.item_start else "<br/>")
            self.open.append((tag, ""))
        elif tag == "div" and "tab-title" in (attrs.get("class") or ""):
            self.out.append("<h4>")
            self.open.append((tag, "</h4>"))
        elif tag in _KEEP or tag in ("h1", "h2", "h3", "h5", "h6"):
            tag_out = tag if tag in _KEEP else "h4"
            self.out.append(f"<{tag_out}>")
            self.open.append((tag, f"</{tag_out}>"))
        elif tag != "img":
            self.open.append((tag, ""))
        self.item_start = tag == "li"

    def handle_startendtag(self, tag, attrs):
        if tag in ("br", "hr") and not self.skipping:
            self.out.append(f"<{tag}/>")

    def handle_endtag(self, tag):
        if tag in _DROP:
            self.skipping = max(0, self.skipping - 1)
        elif not self.skipping and any(t == tag for t, _ in self.open):
            while True:  # close what was left open inside it too
                t, end = self.open.pop()
                self.out.append(end)
                if t == tag:
                    break

    def handle_data(self, data):
        if not self.skipping:
            self.out.append(html.escape(data))
            self.item_start = self.item_start and not data.strip()


def clean_author_html(text):
    c = _Cleaner()
    c.feed(str(text or ""))
    c.close()
    return "".join(c.out + [end for _, end in reversed(c.open)]).strip()
