#!/usr/bin/env python3
"""Draws every card of the eldmark-game organization profile into img/*.svg and refreshes the
devlog block of profile/README.md.

The numbers come from the GitHub API and from three files of the Eldmark repository (README.md,
docs/roadmap.md and web/blog/rss.xml); .github/workflows/redraw.yml runs this every night. The
fonts (Cinzel, Noto Sans, IM Fell English SC and JetBrains Mono, SIL Open Font License, see
fonts/) are subset and inlined into each SVG, so GitHub shows the real type.

If a number cannot be read the script stops instead of drawing a stale or invented one: the
cards of the last good run stay on the profile and the failed run shows up in the Actions tab.

Run: python draw.py   (needs fonttools + brotli, and GITHUB_TOKEN / GH_TOKEN or a logged-in gh CLI)
"""
import base64
import datetime as dt
import html
import io
import json
import os
import re
import subprocess
import sys
import urllib.request
import xml.etree.ElementTree as ET

from fontTools import subset
from fontTools.ttLib import TTFont
from fontTools.varLib import instancer

ORG = "eldmark-game"
REPO = "Eldmark"
RAW = f"https://github.com/{ORG}/.github/raw/main"
ROOT = os.path.dirname(os.path.abspath(__file__))
IMG = os.path.join(ROOT, "img")

C = {
    "bg": "#0c0a09", "bg2": "#13100d", "tile": "#17130f", "line": "#2e261d", "tile_line": "#3b3227",
    "text": "#ece3cf", "dim": "#a99e89", "faint": "#6f665a",
    "gold": "#c9a45c", "gold_bright": "#f0d595", "ember": "#ff8a3d", "ember_hot": "#ffc070",
    "ink": "#0c0a09", "vardheim": "#8fd3f0", "solmarch": "#ecc94f", "askarra": "#e8574e",
}
HEAT = ["#1b1613", "#4a2413", "#8a3a17", "#c85f1f", "#ff8a3d"]
MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
MONTHS_LONG = ["January", "February", "March", "April", "May", "June", "July", "August",
               "September", "October", "November", "December"]

FONTS = {
    "c": ("fonts/cinzel.woff2", "400 900"),
    "n": ("fonts/noto-sans.woff2", "100 900"),
    "f": ("fonts/im-fell-english-sc.woff2", "400"),
    "j": ("fonts/JetBrainsMono.ttf", "100 800"),
}
CSS = (
    ".c{font-family:'c','Trajan Pro','Palatino Linotype',Georgia,serif}"
    ".n{font-family:'n',system-ui,-apple-system,'Segoe UI',Roboto,sans-serif}"
    ".f{font-family:'f','Palatino Linotype',Georgia,serif}"
    ".j{font-family:'j',ui-monospace,SFMono-Regular,Menlo,Consolas,monospace}"
    ".up{animation:up .7s cubic-bezier(.2,.8,.2,1) both}@keyframes up{from{opacity:0;transform:translateY(12px)}}"
    ".pop{transform-box:fill-box;transform-origin:center;animation:pop .5s cubic-bezier(.34,1.56,.64,1) both}"
    "@keyframes pop{from{opacity:0;transform:scale(.35)}}"
    ".stk{transform-box:fill-box;transform-origin:center;animation:stk .6s cubic-bezier(.34,1.56,.64,1) .7s both}"
    "@keyframes stk{from{opacity:0;transform:rotate(-14deg) scale(.6)}}"
    ".fade{animation:fade .25s ease both}@keyframes fade{from{opacity:0}}"
    ".blink{animation:blink 1.1s steps(1) infinite}@keyframes blink{50%{opacity:0}}"
    "@media (prefers-reduced-motion:reduce){*{animation:none!important}}"
)

# The crown of Eld with the two cracks of the Flame, as in the favicon of the website.
CROWN = (
    '<path d="M28 126 L24 46 L60 86 L84 34 L106 80 L120 12 L134 80 L156 34 L180 86 L216 46 L212 126 Z" fill="#e3b85c"/>'
    '<polyline points="100,10 104,40 96,70 104,96 98,130" fill="none" stroke="#ff8a3d" stroke-width="10" stroke-linejoin="round"/>'
    '<polyline points="142,10 136,44 144,74 136,100 142,130" fill="none" stroke="#ff8a3d" stroke-width="10" stroke-linejoin="round"/>'
)


# --------------------------------------------------------------------------- text and fonts
def esc(s):
    return html.escape(str(s), quote=False)


_metrics = {}


def _font_metrics(face, wght):
    key = (face, wght)
    if key not in _metrics:
        f = TTFont(os.path.join(ROOT, FONTS[face][0]))
        if "fvar" in f:
            loc = {a.axisTag: (wght if a.axisTag == "wght" else a.defaultValue) for a in f["fvar"].axes}
            f = instancer.instantiateVariableFont(f, loc)
        _metrics[key] = (f.getBestCmap(), f["hmtx"].metrics, f["head"].unitsPerEm)
    return _metrics[key]


def width(s, size, face="n", wght=400, ls=0.0):
    """Advance width of s in px, measured on the embedded font."""
    cmap, hmtx, upm = _font_metrics(face, wght)
    units = sum(hmtx[cmap.get(ord(ch)) or cmap[0x20]][0] for ch in s)
    return units * size / upm + ls * len(s)


def wrap(s, max_w, size, face="n", wght=400):
    lines, cur = [], ""
    for word in s.split():
        cand = f"{cur} {word}".strip()
        if cur and width(cand, size, face, wght) > max_w:
            lines.append(cur)
            cur = word
        else:
            cur = cand
    return lines + ([cur] if cur else [])


def fit(s, max_w, size, face="n", wght=400, max_lines=2):
    """wrap() cut to max_lines, with an ellipsis when something was left out."""
    lines = wrap(s, max_w, size, face, wght)
    if len(lines) <= max_lines:
        return lines
    lines = lines[:max_lines]
    last = lines[-1]
    while last and width(last + "…", size, face, wght) > max_w:
        last = last[:-1].rstrip()
    lines[-1] = last + "…"
    return lines


def _font_face(face, text):
    path, wght = FONTS[face]
    f = TTFont(os.path.join(ROOT, path))
    opts = subset.Options()
    opts.flavor = "woff2"
    opts.layout_features = ["kern"]
    sub = subset.Subsetter(opts)
    sub.populate(text=text)
    sub.subset(f)
    buf = io.BytesIO()
    f.flavor = "woff2"
    f.save(buf)
    data = base64.b64encode(buf.getvalue()).decode()
    return f"@font-face{{font-family:'{face}';src:url(data:font/woff2;base64,{data}) format('woff2');font-weight:{wght}}}"


def doc(w, h, label, body, card=True, rx=22):
    """Wrap a body into a standalone SVG with the fonts it uses inlined."""
    text = html.unescape("".join(re.findall(r">([^<>]+)<", body))) + " "
    faces = "".join(_font_face(f, text) for f in FONTS if re.search(rf'class="(?:[^"]* )?{f}(?: [^"]*)?"', body))
    frame = ""
    if card:
        frame = (
            f'<defs><radialGradient id="glow" cx="1" cy="0" r="1">'
            f'<stop offset="0" stop-color="{C["ember"]}" stop-opacity=".10"/>'
            f'<stop offset="1" stop-color="{C["ember"]}" stop-opacity="0"/></radialGradient></defs>'
            f'<rect width="{w}" height="{h}" rx="{rx}" fill="{C["bg"]}"/>'
            f'<rect width="{w}" height="{h}" rx="{rx}" fill="url(#glow)"/>'
            f'<rect x=".5" y=".5" width="{w - 1}" height="{h - 1}" rx="{rx - .5}" fill="none" stroke="{C["line"]}"/>'
        )
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" width="{w}" height="{h}" '
        f'role="img" aria-label="{html.escape(label)}"><title>{esc(label)}</title>'
        f"<style>{faces}{CSS}</style>{frame}{body}</svg>"
    )


def save(name, svg):
    os.makedirs(IMG, exist_ok=True)
    with open(os.path.join(IMG, name), "w", encoding="utf-8", newline="\n") as f:
        f.write(svg)
    print(f"img/{name:22s} {len(svg.encode()) / 1024:6.1f} KB")


def arrow(x, y, s, color, sw=2.2):
    """A drawn arrow (the subset fonts have no arrow glyphs). (x, y) is the bottom-left corner."""
    d = f"M{x} {y} L{x + s} {y - s} M{x + s * .3:.1f} {y - s} H{x + s} V{y - s * .7:.1f}"
    return f'<path d="{d}" fill="none" stroke="{color}" stroke-width="{sw}" stroke-linecap="round" stroke-linejoin="round"/>'


def star(cx, cy, r, color):
    import math
    pts = []
    for i in range(10):
        rad = r if i % 2 == 0 else r * .45
        ang = -math.pi / 2 + i * math.pi / 5
        pts.append(f"{cx + rad * math.cos(ang):.1f},{cy + rad * math.sin(ang):.1f}")
    return f'<polygon points="{" ".join(pts)}" fill="{color}"/>'


def fmt(n):
    return f"{n:,}"


def day_str(d):
    return f"{d.day} {MONTHS[d.month - 1]} {d.year}"


def rfc_date(s):
    """The pubDate of an RSS item, without depending on the locale of the machine."""
    parts = s.split()
    return dt.date(int(parts[3]), MONTHS.index(parts[2]) + 1, int(parts[1]))


def _jpeg_size(raw):
    i = 2
    while i < len(raw):
        marker, length = raw[i + 1], int.from_bytes(raw[i + 2:i + 4], "big")
        if marker in (0xC0, 0xC1, 0xC2):
            return int.from_bytes(raw[i + 7:i + 9], "big"), int.from_bytes(raw[i + 5:i + 7], "big")
        i += 2 + length
    raise ValueError("not a JPEG")


# --------------------------------------------------------------------------- data
ORG_QUERY = """query($org:String!){organization(login:$org){
repositories(first:50,privacy:PUBLIC,orderBy:{field:PUSHED_AT,direction:DESC}){nodes{
name description url homepageUrl stargazerCount forkCount pushedAt isArchived
primaryLanguage{name} licenseInfo{spdxId}
defaultBranchRef{name target{... on Commit{history(first:1){totalCount}}}}}}}}"""

HISTORY_QUERY = """query($owner:String!,$name:String!,$since:GitTimestamp!,$after:String){
repository(owner:$owner,name:$name){defaultBranchRef{target{... on Commit{
history(first:100,since:$since,after:$after){pageInfo{hasNextPage endCursor} nodes{committedDate}}}}}}}"""

def first_commit_date(branch):
    """The oldest commit of the default branch. GraphQL only paginates backwards with a cursor,
    so this walks the REST list of commits to its last page."""
    url = f"https://api.github.com/repos/{ORG}/{REPO}/commits?sha={branch}&per_page=100"
    req = urllib.request.Request(url, headers={"Authorization": f"bearer {token()}", "Accept": "application/vnd.github+json"})
    with urllib.request.urlopen(req, timeout=30) as r:
        last = re.search(r"[?&]page=(\d+)>; rel=\"last\"", r.headers.get("Link", ""))
        commits = None if last else json.load(r)
    if commits is None:
        commits = json.loads(get(f"{url}&page={last.group(1)}"))
    if not commits:
        sys.exit("draw.py: the default branch has no commits")
    return dt.date.fromisoformat(commits[-1]["commit"]["committer"]["date"][:10])


def token():
    for var in ("GITHUB_TOKEN", "GH_TOKEN"):
        if os.environ.get(var):
            return os.environ[var]
    try:
        return subprocess.run(["gh", "auth", "token"], capture_output=True, text=True, check=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        sys.exit("No token: set GITHUB_TOKEN or log in with the gh CLI")


def get(url, accept="application/vnd.github+json"):
    req = urllib.request.Request(url, headers={"Authorization": f"bearer {token()}", "Accept": accept})
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.read()


def gql(query, variables):
    req = urllib.request.Request(
        "https://api.github.com/graphql",
        data=json.dumps({"query": query, "variables": variables}).encode(),
        headers={"Authorization": f"bearer {token()}", "Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=30) as r:
        out = json.load(r)
    if out.get("errors"):
        sys.exit(f"GraphQL error: {out['errors']}")
    return out["data"]


def raw(path):
    return get(f"https://raw.githubusercontent.com/{ORG}/{REPO}/main/{path}", accept="text/plain").decode("utf-8")


def must(pattern, text, what, flags=0):
    m = re.search(pattern, text, flags)
    if not m:
        sys.exit(f"draw.py: {what} not found; the source file changed, update draw.py")
    return m


def num(s):
    return int(s.replace(",", ""))


def fetch():
    repos = [r for r in gql(ORG_QUERY, {"org": ORG})["organization"]["repositories"]["nodes"] if not r["isArchived"]]
    main = next((r for r in repos if r["name"] == REPO), None)
    if not main:
        sys.exit(f"draw.py: {ORG}/{REPO} is not a public repository")
    today = dt.datetime.now(dt.timezone.utc).date()
    since = today - dt.timedelta(days=27 * 7)

    days = {}
    for r in repos:
        cursor = None
        while True:
            h = gql(HISTORY_QUERY, {"owner": ORG, "name": r["name"], "since": since.isoformat() + "T00:00:00Z",
                                    "after": cursor})["repository"]["defaultBranchRef"]["target"]["history"]
            for n in h["nodes"]:
                d = dt.date.fromisoformat(n["committedDate"][:10])
                days[d] = days.get(d, 0) + 1
            if not h["pageInfo"]["hasNextPage"]:
                break
            cursor = h["pageInfo"]["endCursor"]

    branch = main["defaultBranchRef"]["name"]
    first = first_commit_date(branch)
    tree = json.loads(get(f"https://api.github.com/repos/{ORG}/{REPO}/git/trees/{branch}?recursive=1"))
    if tree.get("truncated"):
        sys.exit("draw.py: the git tree is truncated, the file count would be wrong")
    files = sum(1 for e in tree["tree"] if e["type"] == "blob")

    readme, roadmap, rss = raw("README.md"), raw("docs/roadmap.md"), raw("web/blog/rss.xml")

    m = must(r"([\d,]+) test methods in (\d+) files", readme, "the test count of README.md")
    tests, test_files = num(m.group(1)), num(m.group(2))
    go_tests = num(must(r"about ([\d,]+) Go tests", readme, "the Go test count of README.md").group(1))

    m = must(r'Current milestone: ([A-Z0-9]+), "([^"]+)"', roadmap, "the current milestone of docs/roadmap.md")
    milestone = {"id": m.group(1), "name": m.group(2)}
    m = must(r"(\d+) of its (\d+) items are closed", roadmap, "the closed items of the current milestone")
    milestone["closed"], milestone["total"] = num(m.group(1)), num(m.group(2))
    m = must(r"whole backlog has (\d+) items, (\d+) of them open", roadmap, "the backlog totals")
    backlog = {"total": num(m.group(1)), "open": num(m.group(2))}
    stages = re.findall(r"^\| (H0|CV1-[a-d]) \| ([\d-]+) \| (\d+) \| (\d+) \|", roadmap, re.M)
    if len(stages) != 5:
        sys.exit("draw.py: the stage table of docs/roadmap.md no longer has its five rows")

    nxt = None
    section = roadmap.split("## What comes next, in order", 1)
    if len(section) == 2:
        m = re.search(r"^\| \d+ \| ([^|]+?) \|", section[1], re.M)
        nxt = m.group(1).strip() if m else None

    posts = []
    for it in ET.fromstring(rss).findall("./channel/item"):
        posts.append({"title": it.findtext("title", "").strip(), "link": it.findtext("link", "").strip(),
                      "date": rfc_date(it.findtext("pubDate", "")), "desc": it.findtext("description", "").strip()})
    posts.sort(key=lambda p: p["date"], reverse=True)
    if len(posts) < 3:
        sys.exit("draw.py: the devlog has fewer than three posts")

    return {
        "today": today, "days": days, "repos": repos, "main": main, "first": first, "files": files,
        "commits": main["defaultBranchRef"]["target"]["history"]["totalCount"],
        "tests": tests, "test_files": test_files, "go_tests": go_tests,
        "milestone": milestone, "backlog": backlog, "stages": stages, "next": nxt, "posts": posts,
    }


# --------------------------------------------------------------------------- cards
def hero(data):
    W, H = 1200, 352
    ms = data["milestone"]
    b = [
        f'<g class="up"><rect x="56" y="78" width="128" height="128" rx="18" fill="{C["bg2"]}" stroke="{C["gold"]}" stroke-width="1.5"/>'
        f'<g transform="translate(72.1 114.5) scale(0.393)">{CROWN}</g></g>',
        f'<text x="214" y="96" class="f up" font-size="16" letter-spacing="2.6" fill="{C["gold"]}" style="animation-delay:.05s">'
        f'THE BROKEN CROWN · AN OPEN-SOURCE MMORPG IN GODOT 4</text>',
    ]
    name, size, ls = "ELDMARK", 80, 3
    bw = width(name, size, "c", 900, ls) + 32
    b.append(
        f'<g class="up" style="animation-delay:.1s"><rect x="208" y="108" width="{bw:.1f}" height="92" rx="6" fill="{C["gold"]}"/>'
        f'<text x="224" y="180" class="c" font-size="{size}" font-weight="900" letter-spacing="{ls}" fill="{C["ink"]}">{name}</text></g>'
    )
    for i, line in enumerate(["Three realms at war over the forts of Eldrun.", "The server decides; the client predicts."]):
        b.append(f'<text x="212" y="{238 + i * 28}" class="n up" font-size="21" fill="{C["dim"]}" style="animation-delay:{.2 + i * .06:.2f}s">{esc(line)}</text>')
    x = 212
    for i, p in enumerate(["godot 4.7", "gdscript", "go · postgresql", "enet", "mit"]):
        w = width(p, 14, "n", 600) + 30
        stroke = C["ember"] if i == 0 else C["tile_line"]
        b.append(
            f'<g class="up" style="animation-delay:{.35 + i * .07:.2f}s"><rect x="{x:.1f}" y="292" width="{w:.1f}" height="36" rx="18" fill="{C["tile"]}" stroke="{stroke}"/>'
            f'<text x="{x + 15:.1f}" y="315" class="n" font-size="14" font-weight="600" fill="{C["text"]}">{esc(p)}</text></g>'
        )
        x += w + 10
    sticker = f'{ms["id"]} · {ms["closed"]}/{ms["total"]}'
    sw = max(width(sticker, 17, "j", 700), width("MILESTONE", 11, "j", 700, 1.5)) + 36
    sx = 1150 - sw
    b.append(
        f'<g class="stk"><g transform="rotate(-4 {sx + sw / 2:.1f} 72)">'
        f'<rect x="{sx:.1f}" y="42" width="{sw:.1f}" height="62" rx="10" fill="{C["ember"]}"/>'
        f'<text x="{sx + 18:.1f}" y="65" class="j" font-size="11" font-weight="700" letter-spacing="1.5" fill="#6b2a0a">MILESTONE</text>'
        f'<text x="{sx + 18:.1f}" y="89" class="j" font-size="17" font-weight="700" fill="{C["ink"]}">{esc(sticker)}</text></g></g>'
    )
    label = "Eldmark: an open-source 3D medieval-fantasy MMORPG made with Godot 4. Three realms at war over the forts of Eldrun."
    save("hero.svg", doc(W, H, label, "".join(b)))


def button(file, label, accent, filled):
    size, h = 15, 40
    tw_ = width(label, size, "n", 700, .3)
    w = round(tw_ + 22 + 14 + 22 + 10)
    fill, stroke, ink = (accent, accent, C["ink"]) if filled else (C["bg"], C["tile_line"], C["text"])
    body = (
        f'<rect x=".75" y=".75" width="{w - 1.5}" height="{h - 1.5}" rx="{(h - 1.5) / 2}" fill="{fill}" stroke="{stroke}" stroke-width="1.5"/>'
        f'<text x="22" y="25.5" class="n" font-size="{size}" font-weight="700" letter-spacing=".3" fill="{ink}">{esc(label)}</text>'
        + arrow(22 + tw_ + 10, 26, 10, ink if filled else accent, 2)
    )
    save(file, doc(w, h, label, body, card=False))


def numbers(data):
    W, H = 1200, 250
    today = data["today"]
    tiles = [
        (fmt(data["commits"]), ["commits on main", f"since {day_str(data['first'])}"]),
        (fmt(data["files"]), ["files tracked in git", "models, textures, audio: no LFS"]),
        (fmt(data["tests"]), ["test methods", f"in {data['test_files']} files, plus {data['go_tests']} in Go"]),
        (fmt((today - data["first"]).days), ["days of work", f"first commit {day_str(data['first'])}"]),
    ]
    b = [
        f'<text x="48" y="74" class="c up" font-size="32" font-weight="800" fill="{C["text"]}">The project, by the numbers</text>',
        f'<text x="1152" y="72" text-anchor="end" class="j up" font-size="13" fill="{C["faint"]}">redrawn every night · {day_str(today)}</text>',
    ]
    tw_ = (1104 - 3 * 16) / 4
    for i, (n, lab) in enumerate(tiles):
        x = 48 + i * (tw_ + 16)
        first = i == 0
        fill = C["ember"] if first else C["tile"]
        stroke = C["ember"] if first else C["tile_line"]
        ink = C["ink"] if first else C["text"]
        sub = "#5e2608" if first else C["dim"]
        b.append(
            f'<g class="up" style="animation-delay:{.15 + i * .1:.2f}s">'
            f'<rect x="{x:.1f}" y="100" width="{tw_:.1f}" height="116" rx="14" fill="{fill}" stroke="{stroke}"/>'
            f'<text x="{x + 20:.1f}" y="160" class="n" font-size="50" font-weight="800" letter-spacing="-1.5" fill="{ink}">{esc(n)}</text>'
            f'<text x="{x + 21:.1f}" y="185" class="n" font-size="13" fill="{sub}">{esc(lab[0])}</text>'
            f'<text x="{x + 21:.1f}" y="203" class="n" font-size="13" fill="{sub}">{esc(lab[1])}</text></g>'
        )
    save("numbers.svg", doc(W, H, f"{tiles[0][0]} commits on main, {tiles[1][0]} files, {tiles[2][0]} test methods, {tiles[3][0]} days of work", "".join(b)))


def roadmap(data):
    ms, stages, bl = data["milestone"], data["stages"], data["backlog"]
    W, top, row_h = 1200, 138, 46
    bar_y = top + len(stages) * row_h + 6
    H = bar_y + 62
    b = [
        f'<text x="48" y="74" class="c up" font-size="32" font-weight="800" fill="{C["text"]}">{esc(ms["id"])}: '
        f'<tspan fill="{C["ember"]}">{ms["closed"]}</tspan> of {ms["total"]} items closed</text>',
        f'<text x="48" y="106" class="f up" font-size="17" letter-spacing="1" fill="{C["dim"]}" style="animation-delay:.06s">{esc(ms["name"])}</text>',
        f'<text x="1152" y="72" text-anchor="end" class="j up" font-size="13" fill="{C["faint"]}">docs/roadmap.md · {day_str(data["today"])}</text>',
    ]
    bx, bw = 300, 720
    for i, (sid, rng, closed, opened) in enumerate(stages):
        y = top + i * row_h
        closed, opened = int(closed), int(opened)
        total = closed + opened
        frac = closed / total if total else 0
        fill = C["gold_bright"] if opened == 0 else C["ember"]
        b.append(
            f'<g class="up" style="animation-delay:{.15 + i * .08:.2f}s">'
            f'<text x="48" y="{y}" class="n" font-size="16" font-weight="700" fill="{C["text"]}">{esc(sid)}</text>'
            f'<text x="132" y="{y}" class="n" font-size="13" fill="{C["faint"]}">items {esc(rng)}</text>'
            f'<rect x="{bx}" y="{y - 14}" width="{bw}" height="18" rx="4" fill="{C["tile"]}" stroke="{C["tile_line"]}"/>'
            + (f'<rect x="{bx}" y="{y - 14}" width="{max(4, bw * frac):.1f}" height="18" rx="4" fill="{fill}"/>' if closed else "")
            + f'<text x="1152" y="{y}" text-anchor="end" class="n" font-size="15" font-weight="700" fill="{C["dim"]}">'
            f'<tspan fill="{fill}">{closed}</tspan> / {total}</text></g>'
        )
    closed_all = bl["total"] - bl["open"]
    b.append(
        f'<g class="up" style="animation-delay:.6s">'
        f'<rect x="48" y="{bar_y}" width="1104" height="6" rx="3" fill="{C["tile"]}"/>'
        f'<rect x="48" y="{bar_y}" width="{max(6, 1104 * closed_all / bl["total"]):.1f}" height="6" rx="3" fill="{C["gold"]}"/>'
        f'<text x="48" y="{bar_y + 34}" class="n" font-size="14" fill="{C["dim"]}">Whole backlog: {fmt(bl["total"])} items, '
        f'<tspan fill="{C["gold_bright"]}">{fmt(closed_all)}</tspan> closed, {fmt(bl["open"])} open</text></g>'
    )
    label = (f'{ms["id"]}, {ms["name"]}: {ms["closed"]} of {ms["total"]} items closed; '
             f'whole backlog {bl["total"]} items, {bl["open"]} open')
    save("roadmap.svg", doc(W, H, label, "".join(b)))


def heatmap(data):
    W, H = 1200, 470
    today, days = data["today"], data["days"]
    start = today - dt.timedelta(days=(today.weekday() + 1) % 7) - dt.timedelta(weeks=25)
    cols = [start + dt.timedelta(weeks=i) for i in range(26)]
    cells = [(ci, (d.weekday() + 1) % 7, d, days.get(d, 0))
             for ci, s in enumerate(cols) for d in (s + dt.timedelta(days=r) for r in range(7)) if d <= today]
    nz = sorted(n for *_, n in cells if n > 0)
    q = [nz[int(len(nz) * f)] for f in (.25, .5, .75)] if nz else [1, 2, 3]
    top = max((n for *_, n in cells), default=0)
    total = sum(n for *_, n in cells)

    pitch, cell = 38, 33
    x0, y0 = 134, 134
    b = [
        f'<text x="48" y="74" class="c up" font-size="32" font-weight="800" fill="{C["text"]}">'
        f'<tspan fill="{C["ember"]}">{fmt(total)}</tspan> commits in the last 26 weeks</text>'
    ]
    last_label = -9
    prev_month = None
    for ci, s in enumerate(cols):
        if s.month != prev_month and ci - last_label >= 3 and ci <= 25:
            b.append(f'<text x="{x0 + ci * pitch:.0f}" y="{y0 - 12}" class="j" font-size="13" fill="{C["faint"]}">{MONTHS[s.month - 1]}</text>')
            last_label = ci
        prev_month = s.month
    for r, lab in ((1, "Mon"), (3, "Wed"), (5, "Fri")):
        b.append(f'<text x="{x0 - 46}" y="{y0 + r * pitch + 22}" class="j" font-size="13" fill="{C["faint"]}">{lab}</text>')
    for ci, row, d, n in cells:
        x, y = x0 + ci * pitch, y0 + row * pitch
        lvl = 0 if n == 0 else 1 + sum(n > t for t in q)
        fill = C["gold_bright"] if n and n == top else HEAT[lvl]
        num = ""
        if n:
            ink = C["ink"] if lvl >= 3 or n == top else C["text"]
            fs = 12 if n < 100 else 11
            num = f'<text x="{x + cell / 2:.1f}" y="{y + cell / 2 + 4:.1f}" text-anchor="middle" class="j" font-size="{fs}" font-weight="700" fill="{ink}">{n}</text>'
        b.append(f'<g class="pop" style="animation-delay:{.2 + ci * .025:.3f}s"><rect x="{x}" y="{y}" width="{cell}" height="{cell}" rx="7" fill="{fill}"/>{num}</g>')
    yl = y0 + 7 * pitch + 34
    b.append(f'<text x="{x0 - 46}" y="{yl}" class="j" font-size="13" fill="{C["faint"]}">commits per day on the default branches · <tspan fill="{C["gold_bright"]}">gold</tspan> is the record</text>')
    lx = 1152 - 5 * 18 - 36
    b.append(f'<text x="{lx - 10}" y="{yl}" text-anchor="end" class="j" font-size="13" fill="{C["faint"]}">less</text>')
    for i, c in enumerate(HEAT):
        b.append(f'<rect x="{lx + i * 18}" y="{yl - 12}" width="14" height="14" rx="3" fill="{c}"/>')
    b.append(f'<text x="1152" y="{yl}" text-anchor="end" class="j" font-size="13" fill="{C["faint"]}">more</text>')
    save("heatmap.svg", doc(W, H, f"{total} commits in the last 26 weeks, per day", "".join(b)))


def terminal(data):
    ms = data["milestone"]
    now = f'{ms["id"]}, {ms["closed"]} of {ms["total"]} items closed'
    if data["next"]:
        now += f'; next: {data["next"]}'
    blocks = [
        ("cat /etc/eldmark", [[("an open-source 3D medieval-fantasy MMORPG made with Godot 4", C["text"])],
                              [("a playable slice, and a base that other games can keep", C["dim"])]]),
        ("ls realms/", [[("vardheim/", C["vardheim"]), ("   ", C["text"]), ("solmarch/", C["solmarch"]),
                        ("   ", C["text"]), ("askarra/", C["askarra"])]]),
        ("cat stack.txt", [[("godot 4.7 · gdscript · go · postgresql · enet", C["text"])]]),
        ("cat now.txt", [[(now, C["text"])]]),
    ]
    fs, cw, lh = 18, 10.8, 30
    rows = sum(1 + len(o) for _, o in blocks) + len(blocks) - 1
    wy, top = 40, 122
    wh = (top - wy) + rows * lh + 26
    W, H = 1200, wy + wh + 40
    b = [
        f'<rect x="48" y="{wy}" width="1104" height="{wh}" rx="14" fill="#100d0b" stroke="{C["tile_line"]}"/>',
        f'<line x1="48" y1="{wy + 40}" x2="1152" y2="{wy + 40}" stroke="{C["tile_line"]}"/>',
        f'<circle cx="72" cy="{wy + 20}" r="6" fill="#e8574e"/><circle cx="92" cy="{wy + 20}" r="6" fill="#3b3227"/><circle cx="112" cy="{wy + 20}" r="6" fill="{C["gold"]}"/>',
        f'<text x="600" y="{wy + 25}" text-anchor="middle" class="j" font-size="13" fill="{C["faint"]}">eldmark@github: ~</text>',
    ]
    clips = []
    x0, t, y = 76, .5, top
    for bi_, (cmd, outs) in enumerate(blocks):
        n = len(cmd)
        xs = x0 + 2 * cw
        step = .055
        vals = ";".join(f"{j * cw:.1f}" for j in range(n + 1))
        kts = ";".join(f"{j / (n + 1):.4f}" for j in range(n + 1))
        clips.append(
            f'<clipPath id="c{bi_}"><rect x="{xs:.1f}" y="{y - 20}" width="0" height="28">'
            f'<animate attributeName="width" calcMode="discrete" begin="{t:.2f}s" dur="{(n + 1) * step:.3f}s" values="{vals}" keyTimes="{kts}" fill="freeze"/></rect></clipPath>'
        )
        b.append(f'<text x="{x0}" y="{y}" class="j fade" style="animation-delay:{t:.2f}s" font-size="{fs}" font-weight="700" fill="{C["ember"]}">$</text>')
        b.append(f'<text x="{xs:.1f}" y="{y}" class="j" font-size="{fs}" font-weight="700" fill="{C["text"]}" clip-path="url(#c{bi_})">{esc(cmd)}</text>')
        t += (n + 1) * step + .2
        for parts in outs:
            y += lh
            spans = "".join(f'<tspan fill="{c}">{esc(s)}</tspan>' for s, c in parts)
            b.append(f'<text x="{x0}" y="{y}" class="j fade" style="animation-delay:{t:.2f}s" font-size="{fs}" xml:space="preserve">{spans}</text>')
            t += .12
        last_len = sum(len(s) for s, _ in outs[-1])
        y += lh * 2
        t += .25
    cx = x0 + last_len * cw + 4
    b.append(f'<g class="fade" style="animation-delay:{t:.2f}s"><rect class="blink" x="{cx:.1f}" y="{y - 2 * lh - 16}" width="10" height="21" fill="{C["ember"]}"/></g>')
    body = f"<defs>{''.join(clips)}</defs>" + "".join(b)
    label = f"Eldmark: an open-source 3D medieval-fantasy MMORPG made with Godot 4; realms vardheim, solmarch and askarra; now: {now}"
    save("terminal.svg", doc(W, H, label, body))


def project(data):
    W, H = 1200, 560
    r = data["main"]
    accent = C["ember"]
    desc = ("Three realms fight over the forts of a central war zone. Action combat with no target lock, "
            "authoritative zone servers, client-side prediction and lag compensation.")
    b = [
        f'<text x="48" y="76" class="j up" font-size="13" font-weight="700" letter-spacing="1.5" fill="{accent}">OPEN SOURCE · GODOT 4 · PRE-ALPHA</text>',
        f'<text x="46" y="140" class="c up" font-size="60" font-weight="800" fill="{C["text"]}" style="animation-delay:.08s">Eldmark</text>',
    ]
    for i, line in enumerate(wrap(desc, 500, 20)):
        b.append(f'<text x="48" y="{186 + i * 29}" class="n up" font-size="20" fill="{C["dim"]}" style="animation-delay:.16s">{esc(line)}</text>')
    b.append(f'<text x="48" y="306" class="j up" font-size="14" fill="{C["faint"]}" style="animation-delay:.22s">gdscript · go · postgresql · enet</text>')
    facts = [fmt(r["stargazerCount"])] if r["stargazerCount"] else []
    if r["licenseInfo"] and r["licenseInfo"]["spdxId"] not in (None, "NOASSERTION"):
        facts.append(r["licenseInfo"]["spdxId"])
    facts.append("pushed " + day_str(dt.date.fromisoformat(r["pushedAt"][:10])))
    icon, tx = (star(55, 331, 7.5, accent), 70) if r["stargazerCount"] else ("", 48)
    b.append(f'<g class="up" style="animation-delay:.26s">{icon}'
             f'<text x="{tx}" y="336" class="j" font-size="14" fill="{C["dim"]}">{esc("   ·   ".join(facts))}</text></g>')
    link = "eldmark-game.github.io"
    lw = width(link, 16, "j", 700)
    b.append(f'<g class="up" style="animation-delay:.3s"><text x="48" y="384" class="j" font-size="16" font-weight="700" fill="{accent}">{esc(link)}</text>{arrow(48 + lw + 8, 385, 11, accent, 2.2)}</g>')

    with open(os.path.join(IMG, "shots", "eldmark.jpg"), "rb") as f:
        raw_ = f.read()
    iw, ih = _jpeg_size(raw_)
    fw = 532
    sh = round(fw * ih / iw)
    fx, fy = 620, 44
    fh = sh + 32
    b.append(
        f'<g class="up" style="animation-delay:.2s"><clipPath id="shot"><rect x="{fx}" y="{fy}" width="{fw}" height="{fh}" rx="12"/></clipPath>'
        f'<g clip-path="url(#shot)"><rect x="{fx}" y="{fy}" width="{fw}" height="{fh}" fill="#100d0b"/>'
        f'<circle cx="{fx + 18}" cy="{fy + 16}" r="5" fill="#e8574e"/><circle cx="{fx + 34}" cy="{fy + 16}" r="5" fill="#3b3227"/><circle cx="{fx + 50}" cy="{fy + 16}" r="5" fill="{accent}"/>'
        f'<text x="{fx + fw / 2}" y="{fy + 20.5}" text-anchor="middle" class="j" font-size="12" fill="{C["faint"]}">Eldmark · Vado Gris</text>'
        f'<image href="data:image/jpeg;base64,{base64.b64encode(raw_).decode()}" x="{fx}" y="{fy + 32}" width="{fw}" height="{sh}" preserveAspectRatio="xMidYMid slice"/></g>'
        f'<rect x="{fx + .5}" y="{fy + .5}" width="{fw - 1}" height="{fh - 1}" rx="11.5" fill="none" stroke="{C["tile_line"]}"/>'
        f'<line x1="{fx}" y1="{fy + 32}" x2="{fx + fw}" y2="{fy + 32}" stroke="{C["tile_line"]}"/></g>'
    )

    ty = 432
    tw_ = (1104 - 4 * 12) / 5
    tiles = [("Realms", "three of them, at war"), ("Combat", "aim, block and dodge"), ("Netcode", "prediction, lag comp"),
             ("Servers", "authoritative zones"), ("Forts", "capture and hold")]
    for i, (name, sub) in enumerate(tiles):
        x = 48 + i * (tw_ + 12)
        stroke = accent if i == 0 else C["tile_line"]
        b.append(
            f'<g class="up" style="animation-delay:{.35 + i * .07:.2f}s"><rect x="{x:.1f}" y="{ty}" width="{tw_:.1f}" height="80" rx="12" fill="{C["tile"]}" stroke="{stroke}"/>'
            f'<text x="{x + 16:.1f}" y="{ty + 32}" class="n" font-size="15" font-weight="700" fill="{C["text"]}"><tspan fill="{C["faint"]}" font-size="12" font-weight="400">{i + 1:02d}  </tspan>{esc(name)}</text>'
            f'<text x="{x + 16:.1f}" y="{ty + 58}" class="n" font-size="12" fill="{C["dim"]}">{esc(sub)}</text></g>'
        )
    save("eldmark.svg", doc(W, H, f"Eldmark: {desc}", "".join(b)))


def devlog(p, i):
    W, H = 1200, 128
    b = [
        f'<text x="48" y="54" class="j up" font-size="11" font-weight="700" letter-spacing="1.5" fill="{C["faint"]}">DEVLOG</text>',
        f'<text x="48" y="80" class="j up" font-size="15" font-weight="700" fill="{C["ember"]}" style="animation-delay:.04s">{day_str(p["date"]).upper()}</text>',
        f'<line x1="200" y1="38" x2="200" y2="96" stroke="{C["line"]}"/>',
        arrow(1132, 76, 14, C["ember"], 2.2),
    ]
    title = fit(p["title"], 860, 24, "n", 700, 1)[0]
    desc = fit(p["desc"], 860, 15, "n", 400, 1)[0]
    b.append(f'<text x="228" y="60" class="n up" font-size="24" font-weight="700" fill="{C["text"]}" style="animation-delay:.08s">{esc(title)}</text>')
    b.append(f'<text x="228" y="92" class="n up" font-size="15" fill="{C["dim"]}" style="animation-delay:.14s">{esc(desc)}</text>')
    save(f"devlog-{i}.svg", doc(W, H, f"{p['title']}: {p['desc']}", "".join(b), rx=18))


def update_readme(posts):
    """The three latest posts change with time, so the links to them are rewritten too."""
    path = os.path.join(ROOT, "profile", "README.md")
    with open(path, encoding="utf-8") as f:
        text = f.read()
    rows = "\n\n".join(f"[![{esc(p['title'])}]({RAW}/img/devlog-{i}.svg)]({p['link']})" for i, p in enumerate(posts[:3], 1))
    block = f"<!-- devlog:start -->\n{rows}\n<!-- devlog:end -->"
    new = re.sub(r"<!-- devlog:start -->.*?<!-- devlog:end -->", lambda _: block, text, flags=re.S)
    if new != text:
        with open(path, "w", encoding="utf-8", newline="\n") as f:
            f.write(new)
        print("profile/README.md      devlog links updated")


# --------------------------------------------------------------------------- main
def main():
    data = fetch()
    hero(data)
    button("btn-website.svg", "eldmark-game.github.io", C["ember"], True)
    button("btn-game.svg", "eldmark-game/Eldmark", C["gold"], False)
    button("btn-devlog.svg", "Devlog", C["ember"], False)
    numbers(data)
    roadmap(data)
    heatmap(data)
    terminal(data)
    project(data)
    for i, p in enumerate(data["posts"][:3], 1):
        devlog(p, i)
    update_readme(data["posts"])


if __name__ == "__main__":
    main()
