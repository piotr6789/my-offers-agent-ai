from offers_agent.sources.justjoin import NEWEST, SITEMAP, JustJoin

PART = "https://justjoin.it/sitemaps/active-jobs/part0.xml"
INDEX = f"<sitemapindex><sitemap><loc>{PART}</loc></sitemap></sitemapindex>"


def urlset(*slugs):
    locs = "".join(f"<url><loc>https://justjoin.it/job-offer/{s}</loc></url>" for s in slugs)
    return f"<urlset>{locs}</urlset>"


class FakeClient:
    def __init__(self, part_text, newest_slugs):
        self.part_text = part_text
        self.part_etag = "v1"
        self.newest = "".join(f'"/job-offer/{s}"' for s in newest_slugs)
        self.part_downloads = 0

    def get_text(self, url):
        return {SITEMAP: INDEX, NEWEST: self.newest}[url]

    def get_if_changed(self, url, etag):
        assert url == PART
        if etag == self.part_etag:
            return None, etag
        self.part_downloads += 1
        return self.part_text, self.part_etag


def test_discover_merges_newest_listing_and_sitemap():
    client = FakeClient(urlset("acme-dev-warszawa-net-11111111"), ["new-co-python-dev-krakow-python"])
    urls = JustJoin(client).discover()
    assert urls == [
        "https://justjoin.it/job-offer/new-co-python-dev-krakow-python",
        "https://justjoin.it/job-offer/acme-dev-warszawa-net-11111111",
    ]


def test_sitemap_part_is_downloaded_only_when_changed():
    client = FakeClient(urlset("acme-dev-warszawa-net-11111111"), [])
    source = JustJoin(client)

    source.discover()
    second = source.discover()
    assert client.part_downloads == 1
    assert second == ["https://justjoin.it/job-offer/acme-dev-warszawa-net-11111111"]

    client.part_etag, client.part_text = "v2", urlset("other-co-qa-engineer-gdansk-testing")
    assert source.discover() == ["https://justjoin.it/job-offer/other-co-qa-engineer-gdansk-testing"]
    assert client.part_downloads == 2
