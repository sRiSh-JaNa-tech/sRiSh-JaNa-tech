#!/usr/bin/env python3
"""
Generate minimalist dark & light GitHub activity + language summary SVGs.
Uses GitHub GraphQL API when GITHUB_TOKEN is available (e.g. GitHub Actions),
and falls back cleanly to public GitHub endpoints when run locally.
"""

from __future__ import annotations

import datetime as dt
import json
import os
import re
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

USERNAME = os.environ.get("GITHUB_USERNAME", "sRiSh-JaNa-tech")
TOKEN = os.environ.get("GITHUB_TOKEN", "").strip()
OUT_DIR = Path(__file__).resolve().parent.parent / "assets"

LANG_COLORS = {
    "Python": "#3572A5",
    "TypeScript": "#3178C6",
    "JavaScript": "#F1E05A",
    "C++": "#F34B7D",
    "C": "#555555",
    "Java": "#B07219",
    "Go": "#00ADD8",
    "Rust": "#DEA584",
    "HTML": "#E34C26",
    "CSS": "#563D7C",
    "Jupyter Notebook": "#DA5B0B",
    "Shell": "#89E051",
    "EJS": "#A91E50",
}

EXCLUDE_LANGS = {
    "Jupyter Notebook",
    "CSS",
    "SCSS",
    "HTML",
    "EJS",
    "Makefile",
    "Batchfile",
    "PowerShell",
    "Inno Setup",
    "Dockerfile",
    "Procfile",
    "Nix",
}


def http_get(url: str, headers: dict[str, str] | None = None) -> str:
    req_headers = {"User-Agent": "sRiSh-JaNa-tech-profile-stats"}
    if headers:
        req_headers.update(headers)
    req = urllib.request.Request(url, headers=req_headers)
    with urllib.request.urlopen(req, timeout=20) as resp:
        return resp.read().decode("utf-8", errors="replace")


def http_post_json(url: str, payload: dict[str, Any], headers: dict[str, str]) -> dict[str, Any]:
    data = json.dumps(payload).encode("utf-8")
    req_headers = {
        "User-Agent": "sRiSh-JaNa-tech-profile-stats",
        "Content-Type": "application/json",
        **headers,
    }
    req = urllib.request.Request(url, data=data, headers=req_headers, method="POST")
    with urllib.request.urlopen(req, timeout=20) as resp:
        return json.loads(resp.read().decode("utf-8"))


def fetch_via_graphql(username: str, token: str) -> dict[str, Any]:
    query = """
    query($login: String!) {
      user(login: $login) {
        repositories(first: 100, ownerAffiliations: OWNER, isFork: false, privacy: PUBLIC) {
          totalCount
          nodes {
            stargazerCount
            languages(first: 10, orderBy: {field: SIZE, direction: DESC}) {
              edges {
                size
                node { name color }
              }
            }
          }
        }
        contributionsCollection {
          contributionCalendar {
            totalContributions
            weeks {
              contributionDays {
                date
                contributionCount
              }
            }
          }
        }
      }
    }
    """
    res = http_post_json(
        "https://api.github.com/graphql",
        {"query": query, "variables": {"login": username}},
        {"Authorization": f"Bearer {token}"},
    )
    user = res["data"]["user"]
    cal = user["contributionsCollection"]["contributionCalendar"]
    days: list[tuple[str, int]] = []
    for week in cal["weeks"]:
        for d in week["contributionDays"]:
            days.append((d["date"], int(d["contributionCount"])))

    lang_bytes: dict[str, int] = {}
    lang_colors: dict[str, str] = {}
    stars = 0
    for repo in user["repositories"]["nodes"]:
        stars += int(repo.get("stargazerCount", 0))
        for edge in repo["languages"]["edges"]:
            name = edge["node"]["name"]
            if name in EXCLUDE_LANGS:
                continue
            lang_bytes[name] = lang_bytes.get(name, 0) + int(edge["size"])
            if edge["node"].get("color"):
                lang_colors[name] = edge["node"]["color"]

    return {
        "total_contributions": int(cal["totalContributions"]),
        "days": sorted(days, key=lambda x: x[0]),
        "public_repos": int(user["repositories"]["totalCount"]),
        "stars": stars,
        "lang_bytes": lang_bytes,
        "lang_colors": lang_colors,
    }


def fetch_via_public(username: str) -> dict[str, Any]:
    # 1. Contributions HTML
    html = http_get(f"https://github.com/users/{username}/contributions")
    m_total = re.search(r"([\d,]+)\s+contributions?\s+in the last year", html)
    total_contribs = int(m_total.group(1).replace(",", "")) if m_total else 0

    # Map td id -> date
    id_to_date: dict[str, str] = {}
    date_to_level: dict[str, int] = {}
    for m in re.finditer(
        r'<td[^>]*id="([^"]+)"[^>]*data-date="(\d{4}-\d{2}-\d{2})"[^>]*data-level="(\d)"',
        html,
    ):
        cid, d_str, lvl = m.group(1), m.group(2), int(m.group(3))
        id_to_date[cid] = d_str
        date_to_level[d_str] = lvl

    # Fallback if attribute order differs
    if not id_to_date:
        for td in re.findall(r"<td\b[^>]*>", html):
            m_d = re.search(r'data-date="(\d{4}-\d{2}-\d{2})"', td)
            m_l = re.search(r'data-level="(\d)"', td)
            m_i = re.search(r'id="([^"]+)"', td)
            if m_d and m_l:
                date_to_level[m_d.group(1)] = int(m_l.group(1))
                if m_i:
                    id_to_date[m_i.group(1)] = m_d.group(1)

    date_to_count: dict[str, int] = {}
    for m in re.finditer(r'<tool-tip[^>]*for="([^"]+)"[^>]*>([^<]+)</tool-tip>', html):
        cid, txt = m.group(1), m.group(2).strip()
        if cid in id_to_date:
            d_str = id_to_date[cid]
            m_num = re.search(r"(\d+)\s+contribution", txt)
            date_to_count[d_str] = int(m_num.group(1)) if m_num else 0

    days: list[tuple[str, int]] = []
    for d_str in sorted(date_to_level.keys()):
        cnt = date_to_count.get(d_str, date_to_level[d_str] * 2)
        days.append((d_str, cnt))

    # 2. Public repos + language breakdown
    repos = json.loads(
        http_get(
            f"https://api.github.com/users/{username}/repos?per_page=100&sort=pushed",
            {"Accept": "application/vnd.github+json"},
        )
    )
    own_repos = [r for r in repos if not r.get("fork")]
    stars = sum(int(r.get("stargazers_count", 0)) for r in own_repos)

    lang_bytes: dict[str, int] = {}
    # Query exact byte breakdown for up to 28 most recently pushed non-fork repos
    for r in own_repos[:28]:
        lang_url = r.get("languages_url")
        if not lang_url:
            continue
        try:
            ldata = json.loads(http_get(lang_url, {"Accept": "application/vnd.github+json"}))
            for name, size in ldata.items():
                if name in EXCLUDE_LANGS:
                    continue
                lang_bytes[name] = lang_bytes.get(name, 0) + int(size)
        except Exception:
            primary = r.get("language")
            if primary and primary not in EXCLUDE_LANGS:
                lang_bytes[primary] = lang_bytes.get(primary, 0) + 10000

    return {
        "total_contributions": total_contribs,
        "days": days,
        "public_repos": len(own_repos),
        "stars": stars,
        "lang_bytes": lang_bytes,
        "lang_colors": {},
    }


def compute_streaks(days: list[tuple[str, int]]) -> tuple[int, int]:
    best = 0
    cur = 0
    for _, cnt in days:
        if cnt > 0:
            cur += 1
            if cur > best:
                best = cur
        else:
            cur = 0

    # Active streak (ending today or yesterday)
    active = 0
    for idx in range(len(days) - 1, -1, -1):
        _, cnt = days[idx]
        if cnt > 0:
            active += 1
        else:
            # Allow today to be 0 if yesterday was active
            if idx == len(days) - 1:
                continue
            break
    return active, best


def weekly_totals(days: list[tuple[str, int]], num_weeks: int = 20) -> list[int]:
    if not days:
        return [0] * num_weeks
    recent = days[-(num_weeks * 7) :]
    buckets: list[int] = []
    for i in range(0, len(recent), 7):
        chunk = recent[i : i + 7]
        buckets.append(sum(c for _, c in chunk))
    while len(buckets) < num_weeks:
        buckets.insert(0, 0)
    return buckets[-num_weeks:]


def build_svg(data: dict[str, Any], theme: str) -> str:
    dark = theme == "dark"
    bg = "#0d1117" if dark else "#ffffff"
    border = "#30363d" if dark else "#d0d7de"
    divider = "#21262d" if dark else "#eaeef2"
    title_col = "#8b949e" if dark else "#59636e"
    val_col = "#f0f6fc" if dark else "#1f2328"
    muted_col = "#6e7681" if dark else "#656d76"
    accent_1 = "#38bdf8" if dark else "#0284c7"
    accent_2 = "#818cf8" if dark else "#4f46e5"
    bar_bg = "#161b22" if dark else "#f3f4f6"

    days = data["days"]
    total_c = data["total_contributions"]
    active_streak, best_streak = compute_streaks(days)
    weeks = weekly_totals(days, num_weeks=20)
    max_w = max(weeks) if weeks and max(weeks) > 0 else 1

    # Build smooth SVG path for 20-week activity sparkline (left side: x=36..430, y=54..110)
    x0, y_bottom, chart_w, chart_h = 36.0, 108.0, 392.0, 48.0
    step_x = chart_w / max(len(weeks) - 1, 1)
    pts: list[tuple[float, float]] = []
    for i, val in enumerate(weeks):
        px = x0 + i * step_x
        py = y_bottom - (val / max_w) * chart_h
        pts.append((px, py))

    # Smooth Catmull-Rom / quadratic spline approximation
    line_parts = [f"M {pts[0][0]:.1f} {pts[0][1]:.1f}"]
    for i in range(len(pts) - 1):
        p0 = pts[i]
        p1 = pts[i + 1]
        cx = (p0[0] + p1[0]) / 2.0
        line_parts.append(f"C {cx:.1f} {p0[1]:.1f}, {cx:.1f} {p1[1]:.1f}, {p1[0]:.1f} {p1[1]:.1f}")
    line_d = " ".join(line_parts)
    area_d = f"{line_d} L {pts[-1][0]:.1f} {y_bottom:.1f} L {pts[0][0]:.1f} {y_bottom:.1f} Z"

    # Subtle peak dot on last point
    last_x, last_y = pts[-1]

    # Top languages (up to 6, dropping < 0.5% noise)
    lang_bytes: dict[str, int] = data["lang_bytes"]
    lang_colors: dict[str, str] = data.get("lang_colors", {})
    raw_sorted = sorted(lang_bytes.items(), key=lambda kv: kv[1], reverse=True)
    raw_total = sum(v for _, v in raw_sorted) or 1
    sorted_langs = [(k, v) for k, v in raw_sorted if (v / raw_total) * 100.0 >= 0.5][:6]
    if not sorted_langs:
        sorted_langs = raw_sorted[:4]
    total_bytes = sum(v for _, v in sorted_langs) or 1

    # Language segmented bar (right side: x=492..864, width=372)
    bar_x, bar_y, bar_w, bar_h = 492.0, 58.0, 372.0, 9.0
    bar_segments: list[str] = []
    curr_x = bar_x
    for idx, (lname, size) in enumerate(sorted_langs):
        pct = size / total_bytes
        if idx < len(sorted_langs) - 1:
            seg_w = max(pct * bar_w, 3.0)
            seg_w = min(seg_w, max(bar_x + bar_w - curr_x, 0.0))
        else:
            seg_w = max(bar_x + bar_w - curr_x, 0.0)
        if seg_w <= 0.0:
            continue
        color = lang_colors.get(lname) or LANG_COLORS.get(lname, accent_1)
        bar_segments.append(
            f'<rect x="{curr_x:.1f}" y="{bar_y:.1f}" width="{seg_w:.1f}" height="{bar_h:.1f}" fill="{color}" />'
        )
        curr_x += seg_w

    # Language legend (2 columns x 3 rows max, super clean)
    legend_items: list[str] = []
    for idx, (lname, size) in enumerate(sorted_langs):
        pct = (size / total_bytes) * 100.0
        color = lang_colors.get(lname) or LANG_COLORS.get(lname, accent_1)
        col = idx % 2
        row = idx // 2
        lx = 492 + col * 192
        ly = 92 + row * 24
        legend_items.append(
            f'<g transform="translate({lx}, {ly})">'
            f'<circle cx="4" cy="-4" r="3.5" fill="{color}" />'
            f'<text x="15" y="0" class="sans" font-size="12.5" font-weight="500" fill="{val_col}">{lname}</text>'
            f'<text x="168" y="0" text-anchor="end" class="mono" font-size="11.5" fill="{muted_col}">{pct:.1f}%</text>'
            f"</g>"
        )

    updated = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d")

    return f'''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 900 176" width="900" height="176" role="img" aria-label="GitHub Activity &amp; Languages for {USERNAME}">
  <defs>
    <linearGradient id="spark-stroke" x1="0%" y1="0%" x2="100%" y2="0%">
      <stop offset="0%" stop-color="{accent_1}" />
      <stop offset="100%" stop-color="{accent_2}" />
    </linearGradient>
    <linearGradient id="spark-fill" x1="0%" y1="0%" x2="0%" y2="100%">
      <stop offset="0%" stop-color="{accent_1}" stop-opacity="0.22" />
      <stop offset="100%" stop-color="{accent_1}" stop-opacity="0.0" />
    </linearGradient>
    <clipPath id="bar-clip">
      <rect x="{bar_x:.1f}" y="{bar_y:.1f}" width="{bar_w:.1f}" height="{bar_h:.1f}" rx="4.5" />
    </clipPath>
  </defs>

  <style>
    .sans {{
      font-family: ui-sans-serif, -apple-system, BlinkMacSystemFont, "Segoe UI", Helvetica, Arial, sans-serif;
    }}
    .mono {{
      font-family: ui-monospace, SFMono-Regular, "SF Mono", Menlo, Consolas, "Liberation Mono", monospace;
    }}
    @keyframes dot-ring {{
      0%, 100% {{ r: 4; opacity: 0.55; }}
      50% {{ r: 9; opacity: 0; }}
    }}
    .live-ring {{
      animation: dot-ring 2.6s ease-out infinite;
    }}
  </style>

  <!-- Card frame -->
  <rect x="0.5" y="0.5" width="899" height="175" rx="14" fill="{bg}" stroke="{border}" stroke-width="1" />

  <!-- Vertical center divider -->
  <line x1="460" y1="24" x2="460" y2="152" stroke="{divider}" stroke-width="1" />

  <!-- LEFT: Activity Sparkline & Key Metrics -->
  <text x="36" y="34" class="mono" font-size="11" font-weight="600" letter-spacing="1.2" fill="{title_col}">
    ACTIVITY · LAST 20 WEEKS
  </text>
  <text x="428" y="34" text-anchor="end" class="mono" font-size="10.5" fill="{muted_col}">
    updated {updated}
  </text>

  <!-- Subtle horizontal chart guides -->
  <line x1="36" y1="60.0" x2="428" y2="60.0" stroke="{divider}" stroke-width="1" stroke-dasharray="2 4" />
  <line x1="36" y1="84.0" x2="428" y2="84.0" stroke="{divider}" stroke-width="1" stroke-dasharray="2 4" />
  <line x1="36" y1="{y_bottom:.1f}" x2="428" y2="{y_bottom:.1f}" stroke="{divider}" stroke-width="1" />

  <!-- Area & Sparkline -->
  <path d="{area_d}" fill="url(#spark-fill)" />
  <path d="{line_d}" fill="none" stroke="url(#spark-stroke)" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" />
  <circle cx="{last_x:.1f}" cy="{last_y:.1f}" r="4" fill="none" stroke="{accent_2}" stroke-width="1.2" class="live-ring" />
  <circle cx="{last_x:.1f}" cy="{last_y:.1f}" r="3.5" fill="{accent_2}" />

  <!-- Compact Metrics Row -->
  <g transform="translate(36, 138)">
    <text x="0" y="0" class="sans" font-size="16" font-weight="700" fill="{val_col}">{total_c:,}</text>
    <text x="0" y="15" class="mono" font-size="10.5" fill="{muted_col}">contributions (1y)</text>

    <text x="150" y="0" class="sans" font-size="16" font-weight="700" fill="{val_col}">{best_streak}d</text>
    <text x="150" y="15" class="mono" font-size="10.5" fill="{muted_col}">best streak{f" · {active_streak}d now" if active_streak > 0 else ""}</text>

    <text x="305" y="0" class="sans" font-size="16" font-weight="700" fill="{val_col}">{data["public_repos"]}</text>
    <text x="305" y="15" class="mono" font-size="10.5" fill="{muted_col}">public repos</text>
  </g>

  <!-- RIGHT: Primary Languages -->
  <text x="492" y="34" class="mono" font-size="11" font-weight="600" letter-spacing="1.2" fill="{title_col}">
    PRIMARY LANGUAGES
  </text>

  <rect x="{bar_x:.1f}" y="{bar_y:.1f}" width="{bar_w:.1f}" height="{bar_h:.1f}" rx="4.5" fill="{bar_bg}" />
  <g clip-path="url(#bar-clip)">
    {"".join(bar_segments)}
  </g>

  {"".join(legend_items)}
</svg>
'''


def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    if TOKEN:
        try:
            data = fetch_via_graphql(USERNAME, TOKEN)
        except Exception as exc:
            print(f"GraphQL fetch failed ({exc}); falling back to public endpoints.")
            data = fetch_via_public(USERNAME)
    else:
        data = fetch_via_public(USERNAME)

    for theme in ("dark", "light"):
        svg = build_svg(data, theme)
        out_path = OUT_DIR / f"stats-{theme}.svg"
        out_path.write_text(svg, encoding="utf-8")
        print(f"Wrote {out_path} ({len(svg)} bytes)")


if __name__ == "__main__":
    main()
