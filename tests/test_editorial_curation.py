"""Editorial recovery policy: only original editorial pages are indexable and pinned in the sitemap;
thin catalog mirrors stay reachable but emit noindex,follow and leave the sitemap."""
import copy, json, re, shutil, sys, tempfile, unittest
from pathlib import Path
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import curation, url_lifecycle, public_assets  # noqa: E402

NS = '{http://www.sitemaps.org/schemas/sitemap/0.9}'
RULES = json.loads((ROOT / 'url.lifecycle').read_text())
HOST = RULES['host']
SITE = 'https://' + HOST + '/'
ED = json.loads((ROOT / 'editorial.json').read_text())


def sitemap(root=ROOT):
    return [n.text for n in ET.parse(root / 'sitemap.xml').getroot().iter(NS + 'loc')]


def robots(text):
    tags = [t for t in re.findall(r'<meta\b[^>]*>', text, re.I) if re.search(r'name=["\']robots["\']', t, re.I)]
    return [re.search(r'content=["\']([^"\']*)', t, re.I)[1].replace(' ', '').lower() for t in tags]


def head_value(text, pattern):
    m = re.search(pattern, text, re.S)
    return None if not m else re.sub(r'\s+', ' ', __import__('html').unescape(m[1])).strip()


def title(text):
    return head_value(text, r'<title>(.*?)</title>')


def description(text):
    return head_value(text, r'<meta name="description" content="([^"]*)"')


def editorial_words(text):
    block = re.search(re.escape(curation.START) + r'(.*?)' + re.escape(curation.END), text, re.S)
    return 0 if not block else curation.word_count(block[1])


def shingles(text, n=5):
    words = re.findall(r"[a-z0-9']+", text.lower())
    return {' '.join(words[i:i + n]) for i in range(len(words) - n + 1)}


class EditorialCurationTests(unittest.TestCase):
    def curated(self):
        return [e['slug'] for e in ED['pages']]

    def test_curated_set_is_substantial_and_unique(self):
        slugs = self.curated()
        self.assertGreaterEqual(len(slugs), 20)
        self.assertEqual(len(slugs), len(set(slugs)))

    def test_curated_pages_have_300_plus_original_words_and_are_indexable(self):
        for slug in self.curated():
            with self.subTest(slug=slug):
                text = (ROOT / 'p' / slug / 'index.html').read_text()
                self.assertGreaterEqual(editorial_words(text), 300)
                self.assertEqual(robots(text), ['index,follow'])
                self.assertEqual(text.count('rel="canonical" href="' + SITE + 'p/' + slug + '/"'), 1)

    def test_editorial_text_is_not_boilerplate_across_pages(self):
        blocks = {}
        for slug in self.curated():
            text = (ROOT / 'p' / slug / 'index.html').read_text()
            blocks[slug] = re.search(re.escape(curation.START) + r'(.*?)' + re.escape(curation.END), text, re.S)[1]
        paragraphs = {}
        for slug, block in blocks.items():
            for para in re.findall(r'<(?:p|li)>(.*?)</(?:p|li)>', block, re.S):
                if curation.word_count(para) >= 12:
                    self.assertNotIn(para, paragraphs, f'{slug} repeats a paragraph from {paragraphs.get(para)}')
                    paragraphs[para] = slug
        grams = {slug: shingles(re.sub(r'<[^>]+>', ' ', b)) for slug, b in blocks.items()}
        slugs = sorted(grams)
        for i, a in enumerate(slugs):
            for b in slugs[i + 1:]:
                jac = len(grams[a] & grams[b]) / max(1, len(grams[a] | grams[b]))
                self.assertLess(jac, 0.12, (a, b, jac))

    def test_sitemap_is_exactly_home_plus_curated_pages(self):
        expected = {SITE} | {SITE + 'p/' + s + '/' for s in self.curated()}
        urls = sitemap()
        self.assertEqual(len(urls), len(set(urls)))
        self.assertEqual(set(urls), expected)

    def test_thin_pages_are_noindex_follow_and_out_of_sitemap(self):
        curated = set(self.curated())
        urls = set(sitemap())
        thin = [p for p in (ROOT / 'p').glob('*/index.html') if p.parent.name not in curated]
        self.assertGreater(len(thin), 100)
        for path in thin:
            with self.subTest(page=path.parent.name):
                self.assertEqual(robots(path.read_text()), ['noindex,follow'])
                self.assertNotIn(SITE + 'p/' + path.parent.name + '/', urls)

    def test_indexable_titles_and_descriptions_are_clean_and_unique(self):
        pages = [ROOT / 'index.html'] + [ROOT / 'p' / s / 'index.html' for s in self.curated()]
        titles, descs = set(), set()
        for path in pages:
            with self.subTest(page=str(path.relative_to(ROOT))):
                text = path.read_text()
                t, d = title(text), description(text)
                self.assertTrue(t and len(t) <= 60, (t, len(t or '')))
                self.assertTrue(d and 120 <= len(d) <= 160, (d, len(d or '')))
                self.assertNotIn(t, titles); self.assertNotIn(d, descs)
                titles.add(t); descs.add(d)

    def test_home_is_an_editorial_guide_linking_every_curated_page(self):
        text = (ROOT / 'index.html').read_text()
        self.assertEqual(robots(text), ['index,follow'])
        self.assertGreaterEqual(editorial_words(text), 300)
        block = re.search(re.escape(curation.START) + r'(.*?)' + re.escape(curation.END), text, re.S)[1]
        for slug in self.curated():
            self.assertIn('href="/p/' + slug + '/"', block, slug)

    def test_lifecycle_and_public_assets_accept_policy(self):
        url_lifecycle.verify(ROOT)
        files = set(public_assets.planned_files(ROOT))
        for path in (ROOT / 'p').glob('*/index.html'):
            self.assertIn('p/' + path.parent.name + '/index.html', files)

    def test_lifecycle_rejects_unlisted_url_without_noindex(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            for name in ('url.lifecycle', 'vercel.json', 'sitemap.xml'):
                shutil.copyfile(ROOT / name, root / name)
            shutil.copytree(ROOT / 'p', root / 'p')
            victim = next(p for p in (root / 'p').glob('*/index.html') if p.parent.name not in set(self.curated())
                          and SITE + 'p/' + p.parent.name + '/' in RULES['captured_public_urls'])
            victim.write_text(victim.read_text().replace('noindex,follow', 'index,follow'))
            with self.assertRaises(ValueError):
                url_lifecycle.verify(root)

    def test_curated_page_stays_pinned_when_it_leaves_the_daily_catalog(self):
        import render_home
        with tempfile.TemporaryDirectory() as d:
            root = Path(d) / 'site'
            shutil.copytree(ROOT, root, ignore=shutil.ignore_patterns('.git', 'tests', 'node_modules'))
            data = json.loads((root / 'data.json').read_text())
            slug = self.curated()[0]
            data['items'] = [i for i in data['items'] if i['slug'] != slug]
            (root / 'data.json').write_text(json.dumps(data))
            shutil.rmtree(root / 'p' / slug)
            render_home.render(root)
            text = (root / 'p' / slug / 'index.html').read_text()
            self.assertIn(SITE + 'p/' + slug + '/', sitemap(root))
            self.assertEqual(robots(text), ['index,follow'])
            self.assertGreaterEqual(editorial_words(text), 300)

    def test_curation_is_idempotent(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d) / 'site'
            shutil.copytree(ROOT, root, ignore=shutil.ignore_patterns('.git', 'tests', 'node_modules'))
            curation.apply(root)
            first = {p: p.read_bytes() for p in list(root.glob('p/*/index.html')) + [root / 'sitemap.xml']}
            curation.apply(root)
            changed = sorted(str(p.relative_to(root)) for p in first if p.read_bytes() != first[p])
            self.assertEqual(changed, [])


if __name__ == '__main__':
    unittest.main()
