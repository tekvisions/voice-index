"""Editorial curation policy (offline, deterministic, no network).

Only pages carrying original editorial analysis (the home guide and the reviewed
pages listed in editorial.json) are indexable and listed in sitemap.xml. Every
other generated catalog mirror under p/ stays published and linked, but emits
robots noindex,follow and is left out of the sitemap. Reviewed pages are pinned:
if a project drops out of the daily GitHub snapshot, its page is rebuilt from the
frozen snapshot stored with the review so the URL never rotates out.
"""
import html
import inspect
import json
import re
from pathlib import Path

START = '<!-- editorial:start -->'
END = '<!-- editorial:end -->'
NS = '{http://www.sitemaps.org/schemas/sitemap/0.9}'
ROBOTS_RE = re.compile(r'<meta\s+name=["\']robots["\'][^>]*>', re.I)


def esc(value):
    return html.escape(str(value or ''), quote=True)


def word_count(fragment):
    text = html.unescape(re.sub(r'<[^>]+>', ' ', fragment))
    return len(re.findall(r"[A-Za-z0-9][A-Za-z0-9'’+.#/-]*", text))


def load(root):
    path = Path(root) / 'editorial.json'
    return json.loads(path.read_text(encoding='utf-8')) if path.is_file() else None


def curated_slugs(root):
    ed = load(root)
    return [entry['slug'] for entry in ed['pages']] if ed else []


def _host(root):
    return json.loads((Path(root) / 'url.lifecycle').read_text(encoding='utf-8'))['host']


def set_robots(document, value):
    tag = f'<meta name="robots" content="{value}">'
    if ROBOTS_RE.search(document):
        # Replace in place so repeated runs never shift surrounding whitespace.
        first = ROBOTS_RE.search(document)
        rest = ROBOTS_RE.sub('', document[first.end():])
        return document[:first.start()] + tag + rest
    stripped = document
    if '<link rel="canonical"' in stripped:
        return re.sub(r'(<link rel="canonical"[^>]*>)', lambda m: m[1] + tag, stripped, count=1)
    return stripped.replace('</head>', tag + '</head>', 1)


def _set_meta(document, title, description):
    document = re.sub(r'<title>.*?</title>', lambda m: f'<title>{esc(title)}</title>', document, count=1, flags=re.S)
    for pattern in (r'(<meta name="description" content=")[^"]*(")', r'(<meta property="og:description" content=")[^"]*(")',
                    r'(<meta name="twitter:description" content=")[^"]*(")'):
        document = re.sub(pattern, lambda m: m[1] + esc(description) + m[2], document, count=1)
    document = re.sub(r'(<meta property="og:title" content=")[^"]*(")', lambda m: m[1] + esc(title) + m[2], document, count=1)
    return document


def _links(text, names):
    """Turn [[slug|label]] markers into internal links to reviewed pages only."""
    def link(match):
        slug, label = match[1], match[2]
        if slug not in names:
            raise ValueError('Editorial link must target a reviewed page: ' + slug)
        return f'<a href="/p/{esc(slug)}/">{esc(label)}</a>'
    parts = re.split(r'(\[\[[a-z0-9-]+\|[^\]]+\]\])', text)
    return ''.join(link(re.fullmatch(r'\[\[([a-z0-9-]+)\|([^\]]+)\]\]', p)) if p.startswith('[[') else esc(p) for p in parts)


def page_block(entry, ed, names):
    sections = ''.join(
        f'<h3>{esc(s["heading"])}</h3>' + ''.join(f'<p>{_links(p, names)}</p>' for p in s['body'])
        for s in entry['sections'])
    choose = ''.join(f'<li>{_links(x, names)}</li>' for x in entry['choose'])
    skip = ''.join(f'<li>{_links(x, names)}</li>' for x in entry['skip'])
    return (f'{START}<section class="editorial" id="editors-analysis" aria-labelledby="editorial-title">'
            f'<p class="editorial-kicker">Editor\'s analysis</p>'
            f'<h2 id="editorial-title">{esc(entry["heading"])}</h2>'
            f'<p class="editorial-lede">{_links(entry["lede"], names)}</p>{sections}'
            f'<div class="editorial-verdict"><div><h3>Choose it when</h3><ul>{choose}</ul></div>'
            f'<div><h3>Skip it when</h3><ul>{skip}</ul></div></div>'
            f'<p class="editorial-note">Reviewed <time datetime="{esc(entry.get("reviewed_on", ed["reviewed_on"]))}">'
            f'{esc(entry.get("reviewed_on", ed["reviewed_on"]))}</time> by the Kymata Labs editors from the project\'s own '
            f'documentation and repository. We did not run benchmarks; star counts and ranks above come from the dated GitHub snapshot. '
            f'<a href="/#editors-guide">How we pick reviews</a></p></section>{END}')


def home_block(ed, names):
    home = ed['home']
    intro = ''.join(f'<p>{_links(p, names)}</p>' for p in home['intro'])
    uses = ''.join(f'<li><strong>{esc(u["need"])}.</strong> {_links(u["advice"], names)}</li>' for u in home['use_cases'])
    by_slug = {e['slug']: e for e in ed['pages']}
    groups = ''
    for group in home['groups']:
        cards = ''.join(f'<li><a href="/p/{esc(s)}/">{esc(by_slug[s]["name"])}</a> <span>{esc(by_slug[s]["blurb"])}</span></li>'
                        for s in group['slugs'])
        groups += f'<div class="editorial-group"><h4>{esc(group["title"])}</h4><ul class="editorial-picks">{cards}</ul></div>'
    listed = {s for g in home['groups'] for s in g['slugs']}
    if listed != set(names):
        raise ValueError('Home guide must link every reviewed page exactly once')
    return (f'{START}<section class="editorial-home-section" id="editors-guide" aria-labelledby="editors-guide-title"><div class="wrap"><div class="editorial editorial-home">'
            f'<p class="editorial-kicker">Editor\'s guide · reviewed {esc(ed["reviewed_on"])}</p>'
            f'<h2 id="editors-guide-title">{esc(home["heading"])}</h2>{intro}'
            f'<h3>How to choose by use case</h3><ul class="editorial-uses">{uses}</ul>'
            f'<h3>{esc(home["picks_heading"])}</h3><div class="editorial-groups">{groups}</div>'
            f'<p class="editorial-note">{esc(home["method"])}</p></div></div></section>{END}')


def apply_home(document, root):
    ed = load(root)
    if not ed:
        return document
    names = set(curated_slugs(root))
    document = re.sub(re.escape(START) + '.*?' + re.escape(END), '', document, flags=re.S)
    block = home_block(ed, names)
    anchor = '<!-- catalog:editorial -->'
    if anchor not in document:
        raise ValueError('home.template needs the <!-- catalog:editorial --> anchor')
    document = document.replace(anchor, anchor + block, 1)
    return _set_meta(set_robots(document, 'index,follow'), ed['home']['title'], ed['home']['description'])


def _render_pinned(root, entry, record, items, stamp):
    import importlib.util
    spec = importlib.util.spec_from_file_location('curation_gen_details', Path(root) / 'gen_details.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    related = [r for r in items if r.get('category') == record.get('category') and r['slug'] != record['slug']][:4]
    if len(inspect.signature(module.page).parameters) >= 3:
        return module.page(record, related, stamp)
    return module.page(record, related)


def apply(root):
    """Pin reviewed pages, inject editorial text, mark thin mirrors noindex,follow, rewrite sitemap."""
    root = Path(root)
    ed = load(root)
    if not ed:
        return None
    host = _host(root)
    site = f'https://{host}/'
    data = json.loads((root / 'data.json').read_text(encoding='utf-8'))
    items = data.get('items', [])
    by_slug = {row['slug']: row for row in items if row.get('slug')}
    names = set(curated_slugs(root))
    for entry in ed['pages']:
        slug = entry['slug']
        path = root / 'p' / slug / 'index.html'
        text = path.read_text(encoding='utf-8') if path.is_file() else ''
        if 'class="detail-head"' not in text:
            record = by_slug.get(slug) or entry['snapshot']
            text = _render_pinned(root, entry, record, items, data.get('generated_at'))
            if 'class="detail-head"' not in text:
                raise ValueError('Pinned page did not render: ' + slug)
            path.parent.mkdir(parents=True, exist_ok=True)
        text = re.sub(re.escape(START) + '.*?' + re.escape(END), '', text, flags=re.S)
        block = page_block(entry, ed, names)
        if '<div class="topics">' in text:
            text = text.replace('<div class="topics">', block + '<div class="topics">', 1)
        else:
            text = text.replace('</main>', block + '</main>', 1)
        text = _set_meta(set_robots(text, 'index,follow'), entry['title'], entry['description'])
        if text.count(START) != 1 or f'rel="canonical" href="{site}p/{slug}/"' not in text:
            raise ValueError('Reviewed page failed its canonical/editorial check: ' + slug)
        path.write_text(text, encoding='utf-8')
    noindexed = 0
    for folder in ('p', 'catalog'):
        for path in sorted((root / folder).glob('*/index.html')):
            if folder == 'p' and path.parent.name in names:
                continue
            text = path.read_text(encoding='utf-8')
            updated = set_robots(text, 'noindex,follow')
            if updated != text:
                path.write_text(updated, encoding='utf-8')
            noindexed += 1
    stamp = (data.get('generated_at') or ed['reviewed_on'])[:10]
    rows = [f'  <url><loc>{site}</loc><lastmod>{stamp}</lastmod></url>']
    rows += [f'  <url><loc>{site}p/{e["slug"]}/</loc><lastmod>{e.get("reviewed_on", ed["reviewed_on"])}</lastmod></url>' for e in ed['pages']]
    (root / 'sitemap.xml').write_text('<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
                                      + '\n'.join(rows) + '\n</urlset>\n', encoding='utf-8')
    return {'curated': len(names), 'noindexed': noindexed}


def is_noindex_follow(text):
    tags = [t for t in re.findall(r'<meta\b[^>]*>', text, re.I) if re.search(r'name=["\']robots["\']', t, re.I)]
    return len(tags) == 1 and re.search(r'content=["\']noindex,\s*follow["\']', tags[0], re.I) is not None


def noindex_pages(root):
    """Published-but-unlisted detail pages governed by the editorial noindex policy."""
    root = Path(root)
    rules_path = root / 'url.lifecycle'
    if not rules_path.is_file() or not json.loads(rules_path.read_text(encoding='utf-8')).get('noindex_policy'):
        return []
    out = []
    for folder in ('p', 'catalog'):
        base = root / folder
        if base.is_dir() and not base.is_symlink():
            for path in sorted(base.glob('*/index.html')):
                if is_noindex_follow(path.read_text(encoding='utf-8')):
                    out.append(path)
    return out


if __name__ == '__main__':
    print(json.dumps(apply(Path(__file__).resolve().parent)))
