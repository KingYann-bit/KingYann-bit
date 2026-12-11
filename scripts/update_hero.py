#!/usr/bin/env python3
"""Regenerate assets/hero.svg from the real state of your public GitHub repos.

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
                label = " · ".join(top)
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
BG, PANEL, LINE, TXT, DIM = "#0d1117", "#161b22", "#30363d", "#e6edf3", "#8b949e"
CY, GR, AM, RD = "#22d3ee", "#34d399", "#fbbf24", "#f87171"
MONO = "font-family:'SFMono-Regular',Consolas,'Liberation Mono',monospace"
SANS = "font-family:'Segoe UI',Helvetica,Arial,sans-serif"
COL = {"done": GR, "run": AM, "queue": DIM}
ICON = {"done": "✔", "run": "⟳", "queue": "◌"}
WORD = {"done": "passed", "run": "in progress", "queue": "queued"}

def render(stages, stats, logs, passing):
    e = escape
    p = [f'''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 900 430" width="900" height="430" role="img" aria-label="CI pipeline: {e(CFG["name"])}">
<defs><style>
text{{{MONO}}} .s{{{SANS}}}
.fade{{opacity:0;animation:in .6s ease forwards}}
@keyframes in{{from{{opacity:0;transform:translateY(6px)}}to{{opacity:1;transform:none}}}}
.pulse{{animation:pl 1.4s ease-in-out infinite}}
@keyframes pl{{50%{{opacity:.35}}}}
.spin{{transform-box:fill-box;transform-origin:center;animation:sp 1.6s linear infinite}}
@keyframes sp{{to{{transform:rotate(360deg)}}}}
.flow{{stroke-dasharray:6 6;animation:fl 1s linear infinite}}
@keyframes fl{{to{{stroke-dashoffset:-12}}}}
.cur{{animation:bl 1s steps(1) infinite}}
@keyframes bl{{50%{{opacity:0}}}}
</style></defs>
<rect width="900" height="430" rx="16" fill="{BG}" stroke="{LINE}"/>
<rect width="900" height="40" rx="16" fill="{PANEL}"/><rect y="24" width="900" height="16" fill="{PANEL}"/>
<circle cx="24" cy="20" r="6" fill="{RD}"/><circle cx="44" cy="20" r="6" fill="{AM}"/><circle cx="64" cy="20" r="6" fill="{GR}"/>
<text x="90" y="25" font-size="13" fill="{DIM}">pipeline · {e(USER)}/main · <tspan fill="{GR if passing else AM}">{"● passing" if passing else "○ idle"}</tspan> · updated {datetime.now(timezone.utc):%Y-%m-%d}</text>
<g class="fade" style="animation-delay:.1s">
<text x="40" y="95" font-size="15" fill="{DIM}"><tspan fill="{GR}">$</tspan> {e(CFG["command"])}<tspan class="cur" fill="{CY}"> ▌</tspan></text>
<text x="40" y="150" class="s" font-size="54" font-weight="800" fill="{TXT}">{e(CFG["name"])}</text>
<text x="40" y="182" class="s" font-size="20" fill="{CY}">{e(CFG["tagline"])}</text>
<text x="40" y="206" font-size="13" fill="{DIM}">{e(CFG["subline"])}</text>
</g>''']
    x = 25
    for i, (n, label, st, info) in enumerate(stages):
        c = COL[st]; d = 0.4 + i * 0.35
        status = WORD[st] + (f" · {info}" if info else "")
        p.append(f'''<g class="fade" style="animation-delay:{d}s">
<rect x="{x}" y="232" width="125" height="92" rx="10" fill="{PANEL}" stroke="{c}" stroke-width="1.6" class="{"pulse" if st == "run" else ""}"/>
<text x="{x+14}" y="260" font-size="16" fill="{c}" class="{"spin" if st == "run" else ""}">{ICON[st]}</text><text x="{x+36}" y="259" font-size="14" font-weight="700" fill="{TXT}">{n}</text>
<text x="{x+14}" y="290" font-size="11" fill="{DIM}">{e(label)}</text>
<text x="{x+14}" y="310" font-size="11" fill="{c}">{e(status)}</text></g>''')
        if i < len(stages) - 1:
            p.append(f'<line x1="{x+127}" y1="278" x2="{x+143}" y2="278" stroke="{c}" stroke-width="2" class="flow"/>')
        x += 145
    for j, (c, ic, t) in enumerate(logs):
        p.append(f'<g class="fade" style="animation-delay:{2.6+j*0.3}s"><text x="40" y="{356+j*20}" font-size="13" fill="{c}">{ic}</text><text x="62" y="{356+j*20}" font-size="13" fill="{TXT}">{e(t[:100])}</text></g>')
    p.append("</svg>")
    return "\n".join(p)

def render_stats(repos, langs, commits):
    e = escape
    stars = sum(r["stargazers_count"] for r in repos)
    forks = sum(r.get("forks_count", 0) for r in repos)
    counters = [("public repos", len(repos), CY), ("stars", stars, AM), ("commits · 30 days", commits, GR), ("forks", forks, RD)]
    total = sum(langs.values()) or 1
    palette = [CY, GR, AM, RD, "#a78bfa"]
    p = [f'''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 900 215" width="900" height="215" role="img" aria-label="GitHub stats">
<defs><style>text{{{MONO}}} .s{{{SANS}}}
.bar{{transform-box:fill-box;transform-origin:left;transform:scaleX(0);animation:g 1.2s cubic-bezier(.2,.8,.2,1) forwards}}
@keyframes g{{to{{transform:scaleX(1)}}}}</style></defs>
<rect width="900" height="215" rx="16" fill="{BG}" stroke="{LINE}"/>
<text x="30" y="36" font-size="13" font-weight="700" fill="{TXT}">## activity</text>
<text x="470" y="36" font-size="13" font-weight="700" fill="{TXT}">## top languages <tspan fill="{DIM}" font-weight="400">(by repo)</tspan></text>''']
    for i, (lab, val, c) in enumerate(counters):
        x = 30 + (i % 2) * 200
        y = 95 + (i // 2) * 72
        p.append(f'<text x="{x}" y="{y}" class="s" font-size="38" font-weight="800" fill="{c}">{val}</text><text x="{x}" y="{y+20}" font-size="12" fill="{DIM}">{e(lab)}</text>')
    for k, (lang, n) in enumerate(langs.most_common(5)):
        y = 68 + k * 28
        pct = round(100 * n / total)
        c = palette[k % len(palette)]
        p.append(f'<text x="470" y="{y}" font-size="12" fill="{TXT}">{e(lang)}</text><text x="860" y="{y}" font-size="12" fill="{DIM}" text-anchor="end">{pct}%</text>')
        p.append(f'<rect x="470" y="{y+6}" width="390" height="7" rx="3.5" fill="{PANEL}"/><rect class="bar" style="animation-delay:{0.12*k}s" x="470" y="{y+6}" width="{max(6, 390*pct/100):.0f}" height="7" rx="3.5" fill="{c}"/>')
    p.append("</svg>")
    return "\n".join(p)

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
    svg = render(stages, None, build_logs(repos, langs, commits, last_push), passing)
    (ROOT / "assets").mkdir(exist_ok=True)
    (ROOT / "assets" / "hero.svg").write_text(svg, encoding="utf-8")
    (ROOT / "assets" / "stats.svg").write_text(render_stats(repos, langs, commits), encoding="utf-8")
    # cache-bust GitHub's image proxy so the new SVG shows up quickly
    rd = ROOT / "README.md"
    if rd.exists():
        txt = rd.read_text(encoding="utf-8")
        new = re.sub(r"\./assets/(hero|stats)\.svg(\?v=\d+)?", lambda m: f"./assets/{m.group(1)}.svg?v={int(time.time())}", txt)
        if new != txt:
            rd.write_text(new, encoding="utf-8")
    print("stages:", [(n, s, i) for n, _, s, i in stages], "| repos:", len(repos), "| commits30d:", commits)

if __name__ == "__main__":
    main()
