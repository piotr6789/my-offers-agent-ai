"""Minimal sitemap parsing (urlset and sitemapindex)."""

import re

_LOC = re.compile(r"<loc>\s*([^<]+?)\s*</loc>")


def parse_locs(xml: str) -> list[str]:
    return _LOC.findall(xml)


def is_index(xml: str) -> bool:
    return "<sitemapindex" in xml
