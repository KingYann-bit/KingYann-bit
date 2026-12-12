#!/usr/bin/env python3
"""Regenerate assets/profile.svg from the real state of your public GitHub repos.

Pipeline stage status is computed from evidence found in your repos:
  done   (green)  -> concrete evidence (Dockerfile, tests, scan workflow, ...)
  run    (amber)  -> partial evidence, or listed in config.json "learning_stages"
  queue  (grey)   -> nothing yet
Only the Python standard library is used. No dependency to install.
"""
import json, os, re, time, urllib.request, urllib.error
from collections import Counter
from datetime import datetime, timezone, timedelta
from pathlib import Path
from xml.sax.saxutils import escape

ROOT = Path(__file__).resolve().parent.parent
CFG = json.loads((ROOT / "scripts" / "config.json").read_text(encoding="utf-8"))
USER = os.environ.get("GH_USER") or CFG["username"]
TOKEN = os.environ.get("GITHUB_TOKEN", "")

# ---------- GitHub API ----------
def api(path):
    req = urllib.request.Request("https://api.github.com" + path, headers={
        "Accept": "application/vnd.github+json",
        "User-Agent": "hero-pipeline-updater",
        **({"Authorization": f"Bearer {TOKEN}"} if TOKEN else {}),
    })
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        if e.code in (404, 409, 422):      # missing / empty repo
            return None
        raise

def fetch_repos():
    repos, page = [], 1
    while True:
        batch = api(f"/users/{USER}/repos?per_page=100&type=owner&sort=pushed&page={page}") or []
        repos += batch
        if len(batch) < 100:
            break
        page += 1
    return [r for r in repos if not r["fork"] and not r["archived"] and r["name"].lower() != USER.lower()]

def push_commits_30d():
    since = datetime.now(timezone.utc) - timedelta(days=30)
    total = 0
    for page in (1, 2, 3):
        events = api(f"/users/{USER}/events/public?per_page=100&page={page}") or []
        for e in events:
            if e["type"] == "PushEvent" and datetime.fromisoformat(e["created_at"].replace("Z", "+00:00")) >= since:
                p = e.get("payload", {})
                total += p.get("distinct_size") or p.get("size") or 1
        if len(events) < 100:
            break
    return total

# ---------- evidence rules ----------
STRONG = {
    "BUILD":   r"(^|/)(dockerfile|docker-compose\.ya?ml|compose\.ya?ml)$|\.github/workflows/[^/]*(build|ci)[^/]*\.ya?ml$",
    "TEST":    r"(^|/)(tests?|__tests__|spec)/|(^|/)test_[^/]*\.py$|\.(test|spec)\.(js|jsx|ts|tsx)$|pytest\.ini$|jest\.config",
    "SCAN":    r"\.github/workflows/[^/]*(codeql|trivy|bandit|semgrep|snyk|sast|security|scan|gitleaks)[^/]*\.ya?ml$|\.github/dependabot\.ya?ml$|(^|/)security\.md$",
    "DEPLOY":  r"\.tf$|(^|/)(k8s|kubernetes|helm)/|\.github/workflows/[^/]*(deploy|release|cd)[^/]*\.ya?ml$|vercel\.json$|netlify\.toml$|fly\.toml$|(^|/)procfile$|serverless\.ya?ml$",
    "MONITOR": r"prometheus|grafana|loki|wazuh|logstash|alertmanager|opentelemetry|sentry",
}
STRONG = {k: re.compile(v) for k, v in STRONG.items()}

def analyse(repos):
    hits = {k: set() for k in STRONG}
    weak = {k: set() for k in STRONG}
    kw = [k.lower() for k in CFG["security_keywords"]]
    for r in repos[: CFG["max_repos"]]:
        name = r["name"]
        tree = api(f"/repos/{USER}/{name}/git/trees/{r['default_branch']}?recursive=1")
        paths = [t["path"].lower() for t in (tree or {}).get("tree", [])]
        for stage, rx in STRONG.items():
            if any(rx.search(p) for p in paths):
                hits[stage].add(name)
        blob = " ".join([name, r.get("description") or "", " ".join(r.get("topics") or [])]).lower()
        if any(k in blob for k in kw):
            weak["SCAN"].add(name)
        if r.get("has_pages") or r.get("homepage"):
            weak["DEPLOY"].add(name)
    return hits, weak

def compute_stages(repos, hits, weak):
    langs = Counter(r["language"] for r in repos if r["language"])
    out = []
    for name in ["CODE", "BUILD", "TEST", "SCAN", "DEPLOY", "MONITOR"]:
        label = CFG["stage_labels"][name]
        if name == "CODE":
            st, info = ("done", f"{len(repos)} repos") if repos else ("queue", "no repo")
            top = [l for l, _ in langs.most_common(3)]
            if top:
                label = " · ".join(top[:2])
        elif hits[name]:
            n = len(hits[name]); st, info = "done", f"{n} repo{'s' if n > 1 else ''}"
        elif weak[name]:
            n = len(weak[name]); st, info = "run", f"{n} repo{'s' if n > 1 else ''}"
        elif name in CFG["learning_stages"]:
            st, info = "run", ""
        else:
            st, info = "queue", ""
        if st == "queue" and name in CFG["learning_stages"]:
            st = "run"
        out.append((name, label[:22], st, info))
    return out, langs

# ---------- SVG ----------
import textwrap
BG, PANEL, LINE, TXT, DIM = "#0d1117", "#161b22", "#30363d", "#e6edf3", "#8b949e"
CY, GR, AM, RD, VI = "#22d3ee", "#34d399", "#fbbf24", "#f87171", "#a78bfa"
MONO = "font-family:'SFMono-Regular',Consolas,'Liberation Mono',monospace"
SANS = "font-family:'Segoe UI',Helvetica,Arial,sans-serif"
COL = {"done": GR, "run": AM, "queue": "#484f58"}
SCOL = {"done": GR, "run": AM, "queue": DIM}
ICON = {"done": "✔", "run": "⟳", "queue": "◌"}
WORD = {"done": "passed", "run": "running", "queue": "queued"}
KIND = {"security": RD, "osint": CY, "ai": VI, "bot": AM, "tool": GR}
e = escape
W, X0, XR = 900, 110, 860          # canvas width, content left, content right


def visual(kind, x, y):
    """Small generated 'screenshot' (190x96) for a project card."""
    c = KIND.get(kind, CY)
    o = [f'<rect x="{x}" y="{y}" width="190" height="96" rx="8" fill="#0a0e14" stroke="{LINE}"/>']
    if kind == "security":
        for i, (lab, col, w) in enumerate([("XSS", RD, 110), ("SQLi", RD, 80), ("Headers", AM, 130), ("TLS", GR, 150)]):
            yy = y + 16 + i * 16
            o.append(f'<circle cx="{x+14}" cy="{yy-3}" r="3.5" fill="{col}"/><text x="{x+24}" y="{yy}" font-size="9" fill="{DIM}">{lab}</text><rect x="{x+68}" y="{yy-8}" width="{w*0.95-40:.0f}" height="6" rx="3" fill="{col}" opacity=".7"/>')
        o.append(f'<text x="{x+12}" y="{y+88}" font-size="9" fill="{GR}">scan complete · 4 findings</text>')
    elif kind == "osint":
        pts = [(x+95, y+44), (x+40, y+22), (x+150, y+24), (x+34, y+68), (x+156, y+66), (x+96, y+76)]
        for px, py in pts[1:]:
            o.append(f'<line x1="{pts[0][0]}" y1="{pts[0][1]}" x2="{px}" y2="{py}" stroke="{c}" opacity=".5" class="flow"/>')
        o.append(f'<circle cx="{pts[0][0]}" cy="{pts[0][1]}" r="10" fill="{c}"/>')
        for px, py in pts[1:]:
            o.append(f'<circle cx="{px}" cy="{py}" r="6" fill="#0a0e14" stroke="{c}" stroke-width="2"/>')
        o.append(f'<text x="{x+12}" y="{y+90}" font-size="9" fill="{DIM}">footprint map</text>')
    elif kind == "ai":
        o.append(f'<circle cx="{x+95}" cy="{y+46}" r="20" fill="{AM}" opacity=".85"/>')
        o.append(f'<rect x="{x+62}" y="{y+18}" width="66" height="58" rx="3" fill="none" stroke="{GR}" stroke-width="1.6" stroke-dasharray="5 3" class="scan"/>')
        o.append(f'<rect x="{x+62}" y="{y+7}" width="56" height="11" rx="2" fill="{GR}"/><text x="{x+66}" y="{y+16}" font-size="8" fill="#0a0e14" font-weight="700">apple 0.97</text>')
        o.append(f'<text x="{x+12}" y="{y+90}" font-size="9" fill="{DIM}">live detection</text>')
    elif kind == "bot":
        o.append(f'<rect x="{x+12}" y="{y+12}" width="110" height="24" rx="10" fill="#1f2933"/><text x="{x+22}" y="{y+28}" font-size="9" fill="{TXT}">/analyse image</text>')
        o.append(f'<rect x="{x+60}" y="{y+42}" width="118" height="24" rx="10" fill="{c}" opacity=".85" class="pulse"/><text x="{x+70}" y="{y+58}" font-size="9" fill="#0a0e14" font-weight="700">claude: done ✔</text>')
        o.append(f'<text x="{x+12}" y="{y+88}" font-size="9" fill="{GR}">● online</text>')
    else:
        for i, segs in enumerate([[(30, CY), (60, VI)], [(20, AM), (80, TXT)], [(50, GR)], [(24, CY), (40, DIM), (50, AM)], [(70, VI)]]):
            xx = x + 14 + (14 if i in (1, 2) else 0)
            for w, col in segs:
                o.append(f'<rect x="{xx}" y="{y+14+i*13}" width="{w}" height="6" rx="3" fill="{col}" opacity=".85"/>')
                xx += w + 6
        o.append(f'<text x="{x+12}" y="{y+90}" font-size="9" fill="{DIM}">editor · terminal</text>')
    return "".join(o)


def chips(items, x, y, maxx):
    out, cx, cy = [], x, y
    for name, st in items:
        w = len(name) * 7.0 + 30
        if cx + w > maxx:
            cx, cy = x, cy + 32
        c = SCOL[st]
        pulse = "pulse" if st == "run" else ""
        tc = TXT if st != "queue" else DIM
        out.append(f'<rect x="{cx:.0f}" y="{cy}" width="{w:.0f}" height="24" rx="12" fill="{PANEL}" stroke="{LINE}"/>'
                   f'<circle cx="{cx+13:.0f}" cy="{cy+12}" r="4" fill="{c}" class="{pulse}"/>'
                   f'<text x="{cx+24:.0f}" y="{cy+16}" font-size="11" fill="{tc}">{e(name)}</text>')
        cx += w + 8
    return "".join(out), cy + 24


def render_profile(stages, repos, langs, commits, passing, logs):
    stars = sum(r["stargazers_count"] for r in repos)
    rmap = {r["name"].lower(): r for r in repos}
    b, delay = [], [0.1]

    def node(y, r=9, c="#8b5cf6", fill=True):
        f = c if fill else BG
        return f'<circle cx="60" cy="{y}" r="{r}" fill="{f}" stroke="{c}" stroke-width="3"/>'

    def label(y, cmd):
        return f'<text x="{X0}" y="{y}" font-size="13" fill="{DIM}"><tspan fill="{GR}">$</tspan> {e(cmd)}</text>'

    def fade(inner):
        delay[0] = min(delay[0] + 0.12, 1.6)
        return f'<g class="fade" style="animation-delay:{delay[0]:.2f}s">{inner}</g>'

    # --- header
    stats_line = (f"{len(repos)} public repos  ·  {stars} ★  ·  {commits} commits in the last 30 days"
                  if repos else "live stats appear after the first workflow run")
    state = "● passing" if passing else "○ idle"
    scol = GR if passing else AM
    b.append(fade(
        node(92)
        + f'<text x="{X0}" y="92" font-size="15" fill="{DIM}"><tspan fill="{GR}">$</tspan> {e(CFG["command"])}<tspan class="cur" fill="{CY}"> ▌</tspan></text>'
        + f'<rect x="{X0}" y="106" width="150" height="26" rx="13" fill="#0e2a30" stroke="{CY}"/><text x="{X0+14}" y="123" font-size="12" font-weight="700" fill="{CY}">HEAD → main</text>'
        + f'<text x="{X0}" y="190" class="s" font-size="56" font-weight="800" fill="{TXT}">{e(CFG["name"])}<tspan fill="{GR}">.</tspan></text>'
        + f'<text x="{X0}" y="222" class="s" font-size="20" fill="{CY}">{e(CFG["tagline"])}</text>'
        + f'<text x="{X0}" y="246" font-size="13" fill="{DIM}">{e(CFG["subline"])}</text>'
        + f'<text x="{X0}" y="274" font-size="12" fill="{DIM}">{stats_line}  ·  <tspan fill="{scol}">{state}</tspan></text>'))

    # --- pipeline strip
    y = 330
    s = [node(y - 4), label(y, "pipeline status")]
    x = X0
    for i, (n, lab, st, info) in enumerate(stages):
        c = COL[st] if st != "queue" else DIM
        status = WORD[st] + (f" · {info}" if info else "")
        cls = "pulse" if st == "run" else ""
        icls = "spin" if st == "run" else ""
        s.append(f'<rect x="{x}" y="{y+16}" width="115" height="84" rx="10" fill="{PANEL}" stroke="{c}" stroke-width="1.6" class="{cls}"/>'
                 f'<text x="{x+12}" y="{y+42}" font-size="14" fill="{c}" class="{icls}">{ICON[st]}</text>'
                 f'<text x="{x+32}" y="{y+41}" font-size="13" font-weight="700" fill="{TXT}">{n}</text>'
                 f'<text x="{x+12}" y="{y+66}" font-size="10" fill="{DIM}">{e(lab[:18])}</text>'
                 f'<text x="{x+12}" y="{y+86}" font-size="10" fill="{c}">{e(status[:18])}</text>')
        if i < len(stages) - 1:
            s.append(f'<line x1="{x+116}" y1="{y+58}" x2="{x+127}" y2="{y+58}" stroke="{c}" stroke-width="2" class="flow"/>')
        x += 127
    b.append(fade("".join(s)))

    # --- projects
    y = 470
    b.append(fade(node(y - 4) + label(y, "git branch --sort=-committerdate")))
    y += 18
    for p in CFG["projects"]:
        c = KIND.get(p["kind"], CY)
        r = rmap.get((p.get("repo") or "").lower())
        extra = f"  ·  ★ {r['stargazers_count']}" if r else ""
        pw = len(p["branch"]) * 7.2 + 26
        desc = textwrap.wrap(p["desc"], 66)[:2]
        dl = "".join(f'<text x="{X0+22}" y="{y+86+i*17}" font-size="12" fill="#b6c0cc">{e(t)}</text>' for i, t in enumerate(desc))
        stack = e(" · ".join(p["stack"])) + e(extra)
        b.append(fade(
            f'<line x1="60" y1="{y+30}" x2="{X0}" y2="{y+30}" stroke="{c}" stroke-width="3"/>' + node(y + 30, 7, c)
            + f'<rect x="{X0}" y="{y}" width="{XR-X0}" height="132" rx="12" fill="{PANEL}" stroke="{LINE}" class="card"/>'
            + f'<rect x="{X0+22}" y="{y+14}" width="{pw:.0f}" height="22" rx="11" fill="{c}" fill-opacity=".14" stroke="{c}"/>'
            + f'<text x="{X0+35}" y="{y+29}" font-size="11" font-weight="700" fill="{c}">{e(p["branch"])}</text>'
            + f'<text x="{X0+22}" y="{y+66}" class="s" font-size="22" font-weight="800" fill="{TXT}">{e(p["title"])}</text>'
            + dl + f'<text x="{X0+22}" y="{y+122}" font-size="11" fill="{DIM}">{stack}</text>'
            + visual(p["kind"], XR - 212, y + 18)))
        y += 148

    # --- toolbox
    b.append(fade(node(y + 14) + label(y + 18, "cat toolbox.yml   # green = done · amber = running · grey = queued")))
    y += 40
    for g, items in CFG["skills"].items():
        svg, ny = chips(items, X0, y + 14, XR)
        b.append(fade(f'<text x="{X0}" y="{y+6}" font-size="11" font-weight="700" fill="{CY}">{e(g)}</text>{svg}'))
        y = ny + 20

    # --- live log
    y += 6
    h = 24 + len(logs) * 22
    t = "".join(f'<text x="{X0+20}" y="{y+42+i*22}" font-size="12" fill="{c}">{ic}</text>'
                f'<text x="{X0+42}" y="{y+42+i*22}" font-size="12" fill="{TXT}">{e(txt[:92])}</text>'
                for i, (c, ic, txt) in enumerate(logs))
    b.append(fade(node(y + 4) + label(y + 8, "tail -f pipeline.log")
                  + f'<rect x="{X0}" y="{y+18}" width="{XR-X0}" height="{h+8}" rx="12" fill="{PANEL}" stroke="{LINE}"/>' + t))
    y += 18 + h + 8 + 40

    # --- CTA
    pills = ["✉ " + CFG["email"], "in " + CFG["linkedin"].split("/")[-1], "↗ portfolio"]
    px, pl = X0 + 22, []
    for txt in pills:
        w = len(txt) * 7.2 + 28
        pl.append(f'<rect x="{px:.0f}" y="{y+118}" width="{w:.0f}" height="28" rx="14" fill="none" stroke="{CY}"/>'
                  f'<text x="{px+14:.0f}" y="{y+136}" font-size="12" fill="{CY}">{e(txt)}</text>')
        px += w + 10
    b.append(fade(
        node(y - 8, 9, GR) + label(y - 4, "./deploy --to your-team")
        + f'<rect x="{X0}" y="{y+8}" width="{XR-X0}" height="150" rx="12" fill="#0e1f1a" stroke="{GR}"/>'
        + f'<text x="{X0+22}" y="{y+54}" class="s" font-size="30" font-weight="800" fill="{TXT}">{e(CFG["cta_title"])}</text>'
        + f'<text x="{X0+22}" y="{y+84}" font-size="13" fill="#b6c0cc">{e(CFG["cta_sub"])}</text>' + "".join(pl)))
    y += 158 + 50
    b.append(fade(node(y, 9, "#8b5cf6", False) + f'<text x="{X0}" y="{y+4}" font-size="12" fill="{DIM}">to be continued…</text>'))
    H = y + 40

    css = (f"text{{{MONO}}} .s{{{SANS}}}"
           ".fade{opacity:0;animation:in .75s cubic-bezier(.22,1,.36,1) both}"
           "@keyframes in{from{opacity:0;transform:translateY(14px) scale(.985)}to{opacity:1;transform:translateY(0) scale(1)}}"
           ".pulse{animation:pl 1.8s ease-in-out infinite}@keyframes pl{50%{opacity:.45}}"
           ".spin{transform-box:fill-box;transform-origin:center;animation:sp 1.2s linear infinite}@keyframes sp{to{transform:rotate(360deg)}}"
           ".flow{stroke-dasharray:6 6;animation:fl .65s linear infinite}@keyframes fl{to{stroke-dashoffset:-12}}"
           ".card{animation:card 4s ease-in-out infinite}@keyframes card{50%{stroke-opacity:.5}}"
           ".scan{animation:scan 2.4s linear infinite}@keyframes scan{to{stroke-dashoffset:-32}}"
           ".cur{animation:bl 1s steps(1) infinite}@keyframes bl{50%{opacity:0}}"
           "@media(prefers-reduced-motion:reduce){.fade{opacity:1;animation:none}.pulse,.spin,.flow,.card,.scan,.cur{animation:none}}")
    top = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" width="{W}" height="{H}" role="img" aria-label="{e(CFG["name"])} · DevSecOps pipeline profile">'
           f'<defs><style>{css}</style>'
           '<linearGradient id="bgg" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#0d1117"/><stop offset="1" stop-color="#0b0f1d"/></linearGradient>'
           f'<linearGradient id="th" gradientUnits="userSpaceOnUse" x1="0" y1="80" x2="0" y2="{H-40}"><stop offset="0" stop-color="{CY}"/><stop offset=".5" stop-color="#8b5cf6"/><stop offset="1" stop-color="{GR}"/></linearGradient></defs>'
           f'<rect width="{W}" height="{H}" rx="16" fill="url(#bgg)" stroke="{LINE}"/>'
           f'<rect width="{W}" height="40" rx="16" fill="{PANEL}"/><rect y="24" width="{W}" height="16" fill="{PANEL}"/>'
           f'<circle cx="24" cy="20" r="6" fill="{RD}"/><circle cx="44" cy="20" r="6" fill="{AM}"/><circle cx="64" cy="20" r="6" fill="{GR}"/>'
           f'<text x="90" y="25" font-size="13" fill="{DIM}">{e(USER)}@pipeline: ~ · updated {datetime.now(timezone.utc):%Y-%m-%d}</text>'
           f'<line x1="60" y1="92" x2="60" y2="{H-40}" stroke="url(#th)" stroke-width="4" stroke-linecap="round" opacity=".9"/>')
    return top + "\n".join(b) + "\n</svg>"


def build_logs(repos, langs, commits, last_push):
    stars = sum(r["stargazers_count"] for r in repos)
    top = ", ".join(l for l, _ in langs.most_common(3))
    lp = f" · last push {last_push:%Y-%m-%d}" if last_push else ""
    return [
        (GR, "✔", f"{len(repos)} public repos shipped · {stars} ★" + (f" · {top}" if top else "")),
        (AM, "⟳", f"{commits} commits in the last 30 days{lp}"),
        (AM, "⟳", "learning: " + " · ".join(CFG["learning"])),
        (DIM, "◌", "queued: " + " · ".join(CFG["queued"])),
        (CY, "→", CFG["status_line"]),
    ]


def main():
    repos = fetch_repos()
    hits, weak = analyse(repos)
    stages, langs = compute_stages(repos, hits, weak)
    commits = push_commits_30d()
    pushes = [datetime.fromisoformat(r["pushed_at"].replace("Z", "+00:00")) for r in repos if r.get("pushed_at")]
    last_push = max(pushes) if pushes else None
    passing = bool(last_push and datetime.now(timezone.utc) - last_push < timedelta(days=30))
    svg = render_profile(stages, repos, langs, commits, passing, build_logs(repos, langs, commits, last_push))
    (ROOT / "assets").mkdir(exist_ok=True)
    (ROOT / "assets" / "profile.svg").write_text(svg, encoding="utf-8")
    rd = ROOT / "README.md"
    if rd.exists():   # cache-bust GitHub's image proxy
        txt = rd.read_text(encoding="utf-8")
        new = re.sub(r"\./assets/profile\.svg(\?v=\d+)?", f"./assets/profile.svg?v={int(time.time())}", txt)
        if new != txt:
            rd.write_text(new, encoding="utf-8")
    print("stages:", [(n, s, i) for n, _, s, i in stages], "| repos:", len(repos), "| commits30d:", commits)


if __name__ == "__main__":
    main()
