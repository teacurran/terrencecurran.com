#!/usr/bin/env python3
"""The parts of the site Asciidoctor does not do.

Asciidoctor renders one page per .adoc file and knows nothing about the other
pages.  A blog needs things that span pages, so this script does them.  It
uses only the Python standard library.

    site.py pre     Before the render.  Reads the header of every post and
                    typeface page and writes the list partials under
                    src/main/asciidoc/_generated/ that the index pages include.

    site.py post    After the render.  Finishes each page in target/site
                    (body class, readable date, canonical and Open Graph tags),
                    then writes feed.xml, sitemap.xml and a redirect page for
                    every old URL named in a post's :page-aliases:.  Ends by
                    checking that every internal link resolves.

    site.py serve   Serves target/site the way the web server does, so
                    /blog/some-post finds blog/some-post.html.

    site.py new "Title of the post"
                    Starts a draft in blog/_drafts/.

A post is src/main/asciidoc/blog/<slug>.adoc with this header:

    = Title of the post
    :revdate: 2027-01-12
    :description: One or two sentences, used in lists, the feed and link previews.
    :page-tags: quarkus, java

Anything under blog/_drafts/ is not rendered and not listed.  Publishing a
draft is moving it up one directory.
"""

from __future__ import annotations

import datetime as dt
import html
import http.server
import os
import re
import sys
from pathlib import Path
from xml.sax.saxutils import escape as xml_escape

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "src" / "main" / "asciidoc"
OUT = ROOT / "target" / "site"
GENERATED = SRC / "_generated"

SITE_URL = "https://terrencecurran.com"
SITE_TITLE = "Terrence Curran"
SITE_DESCRIPTION = "Software architecture, Quarkus and the things I build."
AUTHOR = "Terrence Curran"
FEED_LENGTH = 20
RECENT_LENGTH = 6

# The docinfo footer starts with this, which is how the end of a page's own
# content is found in the rendered HTML.
FOOTER_MARK = "<!-- Injected at the end of every page's <body>"


class SiteError(Exception):
    pass


# ---- Reading sources --------------------------------------------------------

def read_header(path: Path) -> dict:
    """The title and the header attributes of an AsciiDoc file.

    The header is the title line and the attribute lines straight after it,
    up to the first blank line.
    """
    title = None
    attrs: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if title is None:
            if line.startswith("= "):
                title = line[2:].strip()
            elif line.strip() and not line.startswith("//"):
                break
            continue
        if not line.strip():
            break
        m = re.match(r"^:([A-Za-z0-9_-]+):\s*(.*)$", line)
        if m:
            attrs[m.group(1)] = m.group(2).strip()
    if title is None:
        raise SiteError(f"{path.relative_to(ROOT)}: no '= Title' line")
    return {"title": title, "attrs": attrs}


def plain(text: str) -> str:
    """AsciiDoc inline text as plain text, near enough for a list entry."""
    text = re.sub(r"\{(nbsp|sp)\}", " ", text)
    text = re.sub(r"pass:\[(.*?)\]", r"\1", text)
    text = re.sub(r"\+\+(.*?)\+\+", r"\1", text)
    return text.replace("`", "")


def load_posts() -> list[dict]:
    posts = []
    for path in sorted((SRC / "blog").glob("*.adoc")):
        if path.name == "index.adoc" or path.name.startswith("_"):
            continue
        head = read_header(path)
        attrs = head["attrs"]
        rel = path.relative_to(ROOT)
        date_text = attrs.get("revdate")
        if not date_text:
            raise SiteError(f"{rel}: a post needs :revdate: YYYY-MM-DD")
        try:
            date = dt.date.fromisoformat(date_text)
        except ValueError:
            raise SiteError(f"{rel}: :revdate: {date_text} is not YYYY-MM-DD") from None
        updated_text = attrs.get("page-updated")
        posts.append({
            "slug": path.stem,
            "url": f"/blog/{path.stem}",
            "title": plain(head["title"]),
            "date": date,
            "updated": dt.date.fromisoformat(updated_text) if updated_text else date,
            "description": plain(attrs.get("description", "")),
            "tags": [t.strip() for t in attrs.get("page-tags", "").split(",") if t.strip()],
            "aliases": [a.strip() for a in attrs.get("page-aliases", "").split(",") if a.strip()],
        })
    posts.sort(key=lambda p: (p["date"], p["slug"]), reverse=True)
    return posts


def load_typefaces() -> list[dict]:
    faces = []
    for path in sorted((SRC / "typography").glob("*.adoc")):
        if path.name == "index.adoc" or path.name.startswith("_"):
            continue
        head = read_header(path)
        attrs = head["attrs"]
        faces.append({
            "slug": path.stem,
            "url": f"/typography/{path.stem}",
            "title": plain(head["title"]),
            "year": attrs.get("page-year", ""),
            "order": int(attrs.get("page-order", "999")),
            "preview": attrs.get("page-preview", ""),
        })
    faces.sort(key=lambda f: (f["order"], f["title"]))
    return faces


def long_date(date: dt.date) -> str:
    return f"{date.strftime('%B')} {date.day}, {date.year}"


# ---- pre: the list partials ---------------------------------------------------

def post_list_html(posts: list[dict], summaries: bool = False) -> str:
    rows = []
    for p in posts:
        summary = ""
        if summaries and p["description"]:
            summary = f'<span class="summary">{html.escape(p["description"])}</span>'
        rows.append(
            f'<li><a href="{p["url"]}"><span>{html.escape(p["title"])}{summary}</span>'
            f'<time datetime="{p["date"].isoformat()}">{long_date(p["date"])}</time></a></li>'
        )
    return '<ul class="post-list">\n' + "\n".join(rows) + "\n</ul>"


def passthrough(markup: str) -> str:
    return f"++++\n{markup}\n++++\n"


def write_if_changed(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if not path.exists() or path.read_text(encoding="utf-8") != text:
        path.write_text(text, encoding="utf-8")


def pre() -> None:
    posts = load_posts()
    note = "// Generated by scripts/site.py pre.  Do not edit.\n\n"

    write_if_changed(GENERATED / "recent-posts.adoc",
                     note + passthrough(post_list_html(posts[:RECENT_LENGTH], summaries=True)))

    by_year = []
    years: dict[int, list[dict]] = {}
    for p in posts:
        years.setdefault(p["date"].year, []).append(p)
    for year in sorted(years, reverse=True):
        by_year.append(f"== {year}\n\n" + passthrough(post_list_html(years[year])))
    write_if_changed(GENERATED / "all-posts.adoc", note + "\n".join(by_year))

    cards = []
    for f in load_typefaces():
        image = (f'<img class="typeface-preview" src="{html.escape(f["preview"])}" '
                 f'alt="Sample of {html.escape(f["title"])}" loading="lazy" width="1200" height="630">'
                 if f["preview"] else
                 f'<span class="typeface-preview typeface-preview--text">{html.escape(f["title"])}</span>')
        cards.append(
            f'<a class="typeface-card" href="{f["url"]}">{image}'
            f'<span class="typeface-info"><strong>{html.escape(f["title"])}</strong>'
            f'<span>{html.escape(f["year"])}</span></span></a>'
        )
    write_if_changed(GENERATED / "typefaces.adoc",
                     note + passthrough('<div class="typeface-grid">\n' + "\n".join(cards) + "\n</div>"))

    print(f"site.py pre: {len(posts)} posts, {len(cards)} typefaces")


# ---- post: finishing the rendered site ------------------------------------------

def page_url(html_path: Path) -> str:
    """The public path of a rendered file: no .html, and index pages end in /."""
    rel = html_path.relative_to(OUT).as_posix()
    if rel == "index.html":
        return "/"
    if rel.endswith("/index.html"):
        return "/" + rel[: -len("index.html")]
    return "/" + rel[: -len(".html")]


def body_class(url: str) -> str:
    if url == "/":
        return "home"
    if url in ("/blog/", "/typography/"):
        return "listing"
    if url.startswith("/blog/"):
        return "post"
    if url.startswith("/typography/"):
        return "typeface"
    return "page"


def finish_page(path: Path, posts_by_url: dict[str, dict]) -> None:
    text = path.read_text(encoding="utf-8")
    url = page_url(path)
    post = posts_by_url.get(url)

    # Token colours live in site.css, so the stylesheet Rouge links is not shipped.
    text = re.sub(r'<link rel="stylesheet" href="/css/rouge-[a-z0-9_-]+\.css">\n?', "", text)

    text = text.replace('<body class="article">', f'<body class="article {body_class(url)}">', 1)

    title_match = re.search(r"<title>(.*?)</title>", text, re.S)
    title = title_match.group(1).strip() if title_match else SITE_TITLE
    if url != "/" and title_match:
        text = text.replace(title_match.group(0), f"<title>{title} | {SITE_TITLE}</title>", 1)

    desc_match = re.search(r'<meta name="description" content="(.*?)">', text)
    description = desc_match.group(1) if desc_match else html.escape(SITE_DESCRIPTION)

    head = [
        f'<link rel="canonical" href="{SITE_URL}{url}">',
        f'<meta property="og:site_name" content="{SITE_TITLE}">',
        f'<meta property="og:title" content="{title}">',
        f'<meta property="og:description" content="{description}">',
        f'<meta property="og:url" content="{SITE_URL}{url}">',
        f'<meta property="og:type" content="{"article" if post else "website"}">',
    ]
    if not desc_match:
        head.insert(0, f'<meta name="description" content="{description}">')
    if post:
        head.append(f'<meta property="article:published_time" content="{post["date"].isoformat()}">')
    if path.name == "404.html":
        head = ['<meta name="robots" content="noindex">']
    text = text.replace("</head>", "\n".join(head) + "\n</head>", 1)

    if post:
        stamp = f'<time datetime="{post["date"].isoformat()}">{long_date(post["date"])}</time>'
        if post["tags"]:
            stamp += '<span class="tags">' + html.escape(", ".join(post["tags"])) + "</span>"
        text = re.sub(r'<span id="revdate">.*?</span>', stamp, text, count=1)

    path.write_text(text, encoding="utf-8")


def page_content(path: Path) -> str:
    """The inner HTML of a rendered page's #content, with site-absolute URLs made full."""
    text = path.read_text(encoding="utf-8")
    start = text.index('<div id="content">') + len('<div id="content">')
    end = text.index(FOOTER_MARK)
    body = text[start:end]
    footnotes = body.find('<div id="footnotes">')
    main = body if footnotes < 0 else body[:footnotes]
    main = main.rstrip()
    if main.endswith("</div>"):
        main = main[: -len("</div>")]
    main = re.sub(r"<script\b.*?</script>", "", main, flags=re.S)
    main = re.sub(r'(href|src)="/(?!/)', rf'\1="{SITE_URL}/', main)
    return main.strip()


def rfc3339(date: dt.date) -> str:
    return f"{date.isoformat()}T12:00:00Z"


def write_feed(posts: list[dict]) -> None:
    recent = posts[:FEED_LENGTH]
    updated = max((p["updated"] for p in recent), default=dt.date.today())
    lines = [
        '<?xml version="1.0" encoding="utf-8"?>',
        '<feed xmlns="http://www.w3.org/2005/Atom">',
        f"  <title>{xml_escape(SITE_TITLE)}</title>",
        f"  <subtitle>{xml_escape(SITE_DESCRIPTION)}</subtitle>",
        f'  <link href="{SITE_URL}/feed.xml" rel="self" type="application/atom+xml"/>',
        f'  <link href="{SITE_URL}/" rel="alternate" type="text/html"/>',
        f"  <id>{SITE_URL}/</id>",
        f"  <updated>{rfc3339(updated)}</updated>",
        f"  <author><name>{xml_escape(AUTHOR)}</name><uri>{SITE_URL}/</uri></author>",
    ]
    for p in recent:
        content = page_content(OUT / "blog" / f'{p["slug"]}.html')
        lines += [
            "  <entry>",
            f'    <title>{xml_escape(p["title"])}</title>',
            f'    <link href="{SITE_URL}{p["url"]}" rel="alternate" type="text/html"/>',
            f'    <id>{SITE_URL}{p["url"]}</id>',
            f'    <published>{rfc3339(p["date"])}</published>',
            f'    <updated>{rfc3339(p["updated"])}</updated>',
        ]
        if p["description"]:
            lines.append(f'    <summary>{xml_escape(p["description"])}</summary>')
        lines += [f'    <category term="{xml_escape(t, {chr(34): "&quot;"})}"/>' for t in p["tags"]]
        lines += [
            f'    <content type="html">{xml_escape(content)}</content>',
            "  </entry>",
        ]
    lines.append("</feed>")
    (OUT / "feed.xml").write_text("\n".join(lines) + "\n", encoding="utf-8")


def write_sitemap(pages: list[Path], posts_by_url: dict[str, dict]) -> None:
    lines = ['<?xml version="1.0" encoding="utf-8"?>',
             '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">']
    for path in sorted(pages):
        if path.name == "404.html":
            continue
        url = page_url(path)
        post = posts_by_url.get(url)
        lastmod = f'<lastmod>{post["updated"].isoformat()}</lastmod>' if post else ""
        lines.append(f"  <url><loc>{SITE_URL}{url}</loc>{lastmod}</url>")
    lines.append("</urlset>")
    (OUT / "sitemap.xml").write_text("\n".join(lines) + "\n", encoding="utf-8")
    (OUT / "robots.txt").write_text(f"User-agent: *\nAllow: /\n\nSitemap: {SITE_URL}/sitemap.xml\n",
                                    encoding="utf-8")


def write_redirects(posts: list[dict]) -> int:
    """A small page at each old URL that sends the reader to the post's new home.

    Static pages rather than server rules, so the redirects travel with the
    site wherever it is hosted.
    """
    count = 0
    for p in posts:
        for alias in p["aliases"]:
            if not alias.startswith("/") or ".." in alias:
                raise SiteError(f'blog/{p["slug"]}.adoc: alias {alias!r} must be a site path')
            target = OUT / alias.strip("/") / "index.html" if alias.endswith("/") \
                else OUT / (alias.strip("/") + ".html")
            if target.exists():
                raise SiteError(f'blog/{p["slug"]}.adoc: alias {alias} collides with a real page')
            target.parent.mkdir(parents=True, exist_ok=True)
            dest = SITE_URL + p["url"]
            target.write_text(
                "<!DOCTYPE html>\n<html lang=\"en\">\n<head>\n<meta charset=\"UTF-8\">\n"
                f"<title>{html.escape(p['title'])}</title>\n"
                f'<link rel="canonical" href="{dest}">\n'
                '<meta name="robots" content="noindex">\n'
                f'<meta http-equiv="refresh" content="0; url={p["url"]}">\n'
                "</head>\n<body>\n"
                f'<p>This post moved to <a href="{p["url"]}">{html.escape(p["title"])}</a>.</p>\n'
                "</body>\n</html>\n",
                encoding="utf-8")
            count += 1
    return count


def resolves(url_path: str) -> bool:
    """Whether a site path finds a file, by the web server's rules."""
    rel = url_path.split("#")[0].split("?")[0].lstrip("/")
    rel = re.sub(r"%20", " ", rel)
    base = OUT / rel
    if rel == "" or rel.endswith("/"):
        return (base / "index.html").is_file()
    return base.is_file() or Path(str(base) + ".html").is_file() or (base / "index.html").is_file()


def check_links(pages: list[Path]) -> None:
    broken = []
    for path in pages:
        text = path.read_text(encoding="utf-8")
        # Anchored to a real tag, so a URL quoted inside a code listing is not counted.
        for target in set(re.findall(r'<[a-zA-Z][^<>]*?\s(?:href|src)="(/[^"/][^"]*|/)"', text)):
            if not resolves(html.unescape(target)):
                broken.append(f"  {path.relative_to(OUT)}: {target}")
    if broken:
        raise SiteError("broken internal links:\n" + "\n".join(sorted(broken)))


def post() -> None:
    if not (OUT / "index.html").is_file():
        raise SiteError("target/site/index.html is missing.  Run the render first.")
    posts = load_posts()
    posts_by_url = {p["url"]: p for p in posts}
    pages = [p for p in OUT.rglob("*.html")]
    for p in posts:
        if not (OUT / "blog" / f'{p["slug"]}.html').is_file():
            raise SiteError(f'blog/{p["slug"]}.adoc did not render')
    for path in pages:
        if 'name="generator" content="Asciidoctor' in path.read_text(encoding="utf-8", errors="replace")[:600]:
            finish_page(path, posts_by_url)
    rendered = [p for p in pages
                if 'name="generator" content="Asciidoctor' in p.read_text(encoding="utf-8", errors="replace")[:600]]
    write_feed(posts)
    write_sitemap(rendered, posts_by_url)
    redirects = write_redirects(posts)
    check_links(rendered)
    print(f"site.py post: {len(rendered)} pages, {len(posts)} posts in the feed's reach, "
          f"{redirects} redirects, links ok")


# ---- serve -----------------------------------------------------------------------

class Handler(http.server.SimpleHTTPRequestHandler):
    """Serves target/site with the web server's rule that /about finds about.html."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(OUT), **kwargs)

    def send_head(self):
        path = self.path.split("?")[0].split("#")[0]
        local = Path(self.translate_path(path))
        if not local.exists() and not path.endswith("/"):
            if Path(str(local) + ".html").is_file():
                self.path = path + ".html"
        return super().send_head()

    def send_error(self, code, message=None, explain=None):
        page = OUT / "404.html"
        if code == 404 and page.is_file():
            body = page.read_bytes()
            self.send_response(404)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(body)
            return
        super().send_error(code, message, explain)


def serve(port: int) -> None:
    with http.server.ThreadingHTTPServer(("127.0.0.1", port), Handler) as server:
        print(f"Serving http://localhost:{port}/, Ctrl-C to stop")
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


# ---- new ---------------------------------------------------------------------------

def new(title: str) -> None:
    slug = re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")
    if not slug:
        raise SiteError("the title has no letters or digits to make a file name from")
    path = SRC / "blog" / "_drafts" / f"{slug}.adoc"
    if path.exists() or (SRC / "blog" / f"{slug}.adoc").exists():
        raise SiteError(f"{slug}.adoc already exists")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        f"= {title}\n"
        f":revdate: {dt.date.today().isoformat()}\n"
        ":description: One or two sentences that say what the post is about.\n"
        ":page-tags: \n"
        "\n"
        "Write here.\n",
        encoding="utf-8")
    print(path.relative_to(ROOT))


def main(argv: list[str]) -> int:
    command = argv[1] if len(argv) > 1 else ""
    try:
        if command == "pre":
            pre()
        elif command == "post":
            post()
        elif command == "serve":
            serve(int(argv[2]) if len(argv) > 2 else int(os.environ.get("PORT", "8000")))
        elif command == "new" and len(argv) > 2:
            new(" ".join(argv[2:]))
        else:
            print(__doc__)
            return 2
    except SiteError as e:
        print(f"site.py: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
