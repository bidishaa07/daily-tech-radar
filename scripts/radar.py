#!/usr/bin/env python3
"""Daily Tech & Dev Radar.

Collects top Hacker News stories, rising GitHub repositories, and latest
releases from major developer tools. Writes daily structured JSON data,
human-readable Markdown digests, and regenerates the repository README.md.

Uses only the Python standard library.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
SOURCES_PATH = ROOT / "sources.json"
DATA_DIR = ROOT / "data"
ARCHIVE_DIR = ROOT / "archive"
README_PATH = ROOT / "README.md"

USER_AGENT = "daily-tech-radar/1.0 (+https://github.com)"
HN_API = "https://hacker-news.firebaseio.com/v0"
GITHUB_API = "https://api.github.com"


def load_config(path: Path = SOURCES_PATH) -> dict[str, Any]:
    with path.open("r", encoding="utf-8") as f:
        return json.load(f)


def http_get_json(url: str, headers: dict[str, str] | None = None, timeout: int = 15) -> Any:
    req_headers = {"User-Agent": USER_AGENT, "Accept": "application/json"}
    if headers:
        req_headers.update(headers)
    req = urllib.request.Request(url, headers=req_headers)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def github_headers() -> dict[str, str]:
    headers = {"Accept": "application/vnd.github+json"}
    token = os.environ.get("GITHUB_TOKEN", "").strip()
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return headers


def fetch_hacker_news(limit: int = 10) -> list[dict[str, Any]]:
    ids = http_get_json(f"{HN_API}/topstories.json")
    stories: list[dict[str, Any]] = []
    for story_id in ids[: limit * 3]:
        if len(stories) >= limit:
            break
        try:
            item = http_get_json(f"{HN_API}/item/{story_id}.json", timeout=10)
        except Exception:
            continue
        if not item or item.get("type") != "story" or not item.get("title"):
            continue
        hn_url = f"https://news.ycombinator.com/item?id={story_id}"
        stories.append(
            {
                "id": story_id,
                "title": item["title"].strip(),
                "url": item.get("url") or hn_url,
                "hn_url": hn_url,
                "score": int(item.get("score") or 0),
                "comments": int(item.get("descendants") or 0),
                "by": item.get("by") or "unknown",
            }
        )
    return stories


def fetch_github_rising(limit: int = 10, days_back: int = 7, today: dt.date | None = None) -> list[dict[str, Any]]:
    ref_date = today or dt.datetime.now(dt.timezone.utc).date()
    since = (ref_date - dt.timedelta(days=days_back)).isoformat()
    query = urllib.parse.urlencode(
        {
            "q": f"created:>{since}",
            "sort": "stars",
            "order": "desc",
            "per_page": str(limit),
        }
    )
    payload = http_get_json(f"{GITHUB_API}/search/repositories?{query}", headers=github_headers())
    repos: list[dict[str, Any]] = []
    for item in payload.get("items", [])[:limit]:
        repos.append(
            {
                "full_name": item.get("full_name", ""),
                "url": item.get("html_url", ""),
                "description": (item.get("description") or "No description provided.").strip(),
                "language": item.get("language") or "Unknown",
                "stars": int(item.get("stargazers_count") or 0),
                "forks": int(item.get("forks_count") or 0),
            }
        )
    return repos


def fetch_releases(repo_list: list[str]) -> list[dict[str, Any]]:
    headers = github_headers()
    releases: list[dict[str, Any]] = []
    for repo in repo_list:
        try:
            item = http_get_json(f"{GITHUB_API}/repos/{repo}/releases/latest", headers=headers, timeout=12)
        except urllib.error.HTTPError:
            continue
        except Exception:
            continue
        published = (item.get("published_at") or "")[:10]
        releases.append(
            {
                "repo": repo,
                "tag": item.get("tag_name") or item.get("name") or "unknown",
                "name": (item.get("name") or item.get("tag_name") or "").strip(),
                "url": item.get("html_url") or f"https://github.com/{repo}/releases",
                "published_date": published,
            }
        )
    return releases


def load_previous_snapshot(current_date: str) -> dict[str, Any] | None:
    if not DATA_DIR.exists():
        return None
    candidates = sorted(p for p in DATA_DIR.rglob("*.json") if p.stem < current_date)
    if not candidates:
        return None
    try:
        with candidates[-1].open("r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return None


def mark_new_releases(releases: list[dict[str, Any]], previous: dict[str, Any] | None) -> list[dict[str, Any]]:
    prev_tags: dict[str, str] = {}
    if previous:
        for rel in previous.get("releases", []):
            prev_tags[rel.get("repo", "")] = rel.get("tag", "")
    enriched: list[dict[str, Any]] = []
    for rel in releases:
        copy = dict(rel)
        old_tag = prev_tags.get(rel["repo"])
        copy["is_new"] = bool(old_tag and old_tag != rel["tag"])
        enriched.append(copy)
    return enriched


def escape_md(text: str) -> str:
    return text.replace("|", "\\|").replace("\r", " ").replace("\n", " ").strip()


def truncate(text: str, max_len: int = 100) -> str:
    cleaned = escape_md(text)
    if len(cleaned) <= max_len:
        return cleaned
    return cleaned[: max_len - 1].rstrip() + "…"


def render_digest_sections(snapshot: dict[str, Any]) -> str:
    lines: list[str] = []

    hn = snapshot.get("hacker_news", [])
    lines.append("## Hacker News Top Stories")
    if hn:
        lines.append("")
        lines.append("| # | Story | Points | Comments | Discussion |")
        lines.append("|---:|---|---:|---:|---|")
        for idx, story in enumerate(hn, start=1):
            title = escape_md(story["title"])
            lines.append(
                f"| {idx} | [{title}]({story['url']}) | {story['score']} | {story['comments']} | [HN]({story['hn_url']}) |"
            )
    else:
        lines.append("")
        lines.append("_No Hacker News stories fetched for this run._")

    repos = snapshot.get("github_rising", [])
    lines.append("")
    lines.append("## Rising GitHub Repositories (Last 7 Days)")
    if repos:
        lines.append("")
        lines.append("| # | Repository | Language | Stars | Forks | Description |")
        lines.append("|---:|---|---|---:|---:|---|")
        for idx, repo in enumerate(repos, start=1):
            desc = truncate(repo["description"], 90)
            lines.append(
                f"| {idx} | [{repo['full_name']}]({repo['url']}) | {escape_md(repo['language'])} | {repo['stars']:,} | {repo['forks']:,} | {desc} |"
            )
    else:
        lines.append("")
        lines.append("_No rising GitHub repositories fetched for this run._")

    releases = snapshot.get("releases", [])
    lines.append("")
    lines.append("## Tracked Developer Tool Releases")
    if releases:
        lines.append("")
        lines.append("| Tool | Latest Version | Released | Status |")
        lines.append("|---|---|---|---|")
        for rel in releases:
            status = "NEW" if rel.get("is_new") else "Latest"
            lines.append(
                f"| [{rel['repo']}](https://github.com/{rel['repo']}) | [{escape_md(rel['tag'])}]({rel['url']}) | {rel.get('published_date') or '—'} | `{status}` |"
            )
    else:
        lines.append("")
        lines.append("_No release updates fetched for this run._")

    return "\n".join(lines)


def render_daily_markdown(snapshot: dict[str, Any]) -> str:
    date_str = snapshot["date"]
    generated_at = snapshot["generated_at"]
    sections = render_digest_sections(snapshot)
    errors = snapshot.get("errors", [])
    error_block = ""
    if errors:
        items = "\n".join(f"- {e}" for e in errors)
        error_block = f"\n\n## Fetch Notes\n\n{items}"

    return (
        f"# Daily Tech & Dev Radar — {date_str}\n\n"
        f"> Generated at `{generated_at}` · "
        f"[JSON Data](../../data/{date_str[:4]}/{date_str}.json) · "
        f"[Back to Dashboard](../../README.md)\n\n"
        f"{sections}{error_block}\n"
    )


def list_archive_entries(limit: int = 30) -> list[dict[str, Any]]:
    if not DATA_DIR.exists():
        return []
    files = sorted(DATA_DIR.rglob("*.json"), reverse=True)
    entries: list[dict[str, Any]] = []
    for path in files[:limit]:
        date_str = path.stem
        year = date_str[:4]
        try:
            with path.open("r", encoding="utf-8") as f:
                data = json.load(f)
        except Exception:
            continue
        entries.append(
            {
                "date": date_str,
                "md_path": f"archive/{year}/{date_str}.md",
                "json_path": f"data/{year}/{date_str}.json",
                "hn_count": len(data.get("hacker_news", [])),
                "repo_count": len(data.get("github_rising", [])),
                "new_releases": sum(1 for r in data.get("releases", []) if r.get("is_new")),
            }
        )
    return entries


def count_total_archives() -> int:
    if not DATA_DIR.exists():
        return 0
    return sum(1 for _ in DATA_DIR.rglob("*.json"))


def render_readme(snapshot: dict[str, Any], archive_entries: list[dict[str, Any]], total_days: int) -> str:
    date_str = snapshot["date"]
    generated_at = snapshot["generated_at"]
    sections = render_digest_sections(snapshot)
    new_rel_count = sum(1 for r in snapshot.get("releases", []) if r.get("is_new"))

    archive_rows = "\n".join(
        f"| [{e['date']}]({e['md_path']}) | {e['hn_count']} | {e['repo_count']} | {e['new_releases']} | [JSON]({e['json_path']}) |"
        for e in archive_entries
    )
    if not archive_rows:
        archive_rows = "| — | — | — | — | — |"

    return (
        "# Daily Tech & Dev Radar\n\n"
        "An automated daily digest that curates top **Hacker News** stories, "
        "**rising GitHub repositories**, and **latest releases** from major developer tools "
        "into a searchable Markdown & JSON archive.\n\n"
        f"- **Latest issue:** [{date_str}](archive/{date_str[:4]}/{date_str}.md)\n"
        f"- **Days archived:** `{total_days}`\n"
        f"- **New releases today:** `{new_rel_count}`\n"
        f"- **Last updated:** `{generated_at}`\n\n"
        "---\n\n"
        f"{sections}\n\n"
        "---\n\n"
        "## Recent Archive\n\n"
        "| Date | HN Stories | Rising Repos | New Releases | Data |\n"
        "|---|---:|---:|---:|---|\n"
        f"{archive_rows}\n\n"
        "---\n\n"
        "## How It Works\n\n"
        "1. `.github/workflows/daily-radar.yml` runs daily via GitHub Actions (and supports manual triggers).\n"
        "2. `scripts/radar.py` (Python standard library only) fetches fresh public data from the Hacker News API and GitHub API.\n"
        "3. Structured snapshots are saved under `data/YYYY/YYYY-MM-DD.json` and readable digests under `archive/YYYY/YYYY-MM-DD.md`.\n"
        "4. This `README.md` dashboard is regenerated with the latest highlights and archive index.\n"
        "5. Edit `sources.json` to customize tracked tools or fetch limits.\n\n"
        "## Local Usage\n\n"
        "```bash\n"
        "python scripts/radar.py\n"
        "python scripts/radar.py --dry-run\n"
        "python -m unittest discover -s tests\n"
        "```\n"
    )


def build_snapshot(config: dict[str, Any], target_date: dt.date) -> dict[str, Any]:
    date_str = target_date.isoformat()
    generated_at = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    errors: list[str] = []

    try:
        hn_stories = fetch_hacker_news(limit=int(config.get("hacker_news_limit", 10)))
    except Exception as exc:
        hn_stories = []
        errors.append(f"Hacker News fetch failed: {exc}")

    try:
        github_repos = fetch_github_rising(
            limit=int(config.get("github_trending_limit", 10)),
            days_back=int(config.get("github_trending_days_back", 7)),
            today=target_date,
        )
    except Exception as exc:
        github_repos = []
        errors.append(f"GitHub rising repos fetch failed: {exc}")

    try:
        raw_releases = fetch_releases(list(config.get("tracked_releases", [])))
    except Exception as exc:
        raw_releases = []
        errors.append(f"GitHub releases fetch failed: {exc}")

    previous = load_previous_snapshot(date_str)
    releases = mark_new_releases(raw_releases, previous)

    return {
        "date": date_str,
        "generated_at": generated_at,
        "hacker_news": hn_stories,
        "github_rising": github_repos,
        "releases": releases,
        "errors": errors,
    }


def snapshot_path_for(target_date: dt.date) -> Path:
    date_str = target_date.isoformat()
    return DATA_DIR / date_str[:4] / f"{date_str}.json"


def load_or_init_snapshot(target_date: dt.date) -> dict[str, Any]:
    path = snapshot_path_for(target_date)
    if path.exists():
        try:
            with path.open("r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict):
                data.setdefault("hacker_news", [])
                data.setdefault("github_rising", [])
                data.setdefault("releases", [])
                data.setdefault("errors", [])
                data["date"] = target_date.isoformat()
                return data
        except Exception:
            pass
    return {
        "date": target_date.isoformat(),
        "generated_at": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
        "hacker_news": [],
        "github_rising": [],
        "releases": [],
        "errors": [],
    }


def save_snapshot_json(snapshot: dict[str, Any]) -> Path:
    date_str = snapshot["date"]
    json_path = DATA_DIR / date_str[:4] / f"{date_str}.json"
    json_path.parent.mkdir(parents=True, exist_ok=True)
    with json_path.open("w", encoding="utf-8") as f:
        json.dump(snapshot, f, indent=2, ensure_ascii=False)
        f.write("\n")
    return json_path


def write_archive_markdown(snapshot: dict[str, Any]) -> Path:
    date_str = snapshot["date"]
    md_path = ARCHIVE_DIR / date_str[:4] / f"{date_str}.md"
    md_path.parent.mkdir(parents=True, exist_ok=True)
    with md_path.open("w", encoding="utf-8") as f:
        f.write(render_daily_markdown(snapshot))
    return md_path


def write_readme_file(snapshot: dict[str, Any]) -> Path:
    archive_entries = list_archive_entries(limit=30)
    total_days = count_total_archives()
    readme_content = render_readme(snapshot, archive_entries, total_days)
    with README_PATH.open("w", encoding="utf-8") as f:
        f.write(readme_content)
    return README_PATH


def write_outputs(snapshot: dict[str, Any]) -> tuple[Path, Path, Path]:
    json_path = save_snapshot_json(snapshot)
    md_path = write_archive_markdown(snapshot)
    readme_path = write_readme_file(snapshot)
    return json_path, md_path, readme_path


def run_source(source: str, config: dict[str, Any], target_date: dt.date, dry_run: bool = False) -> int:
    date_str = target_date.isoformat()
    now_utc = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    snapshot = load_or_init_snapshot(target_date)

    if source == "hn":
        stories = fetch_hacker_news(limit=int(config.get("hacker_news_limit", 10)))
        if not stories:
            print("Error: no Hacker News stories fetched.", file=sys.stderr)
            return 1
        snapshot["hacker_news"] = stories
        snapshot["generated_at"] = now_utc
        if dry_run:
            print(f"[dry-run] hn {date_str}: {len(stories)} stories")
            return 0
        path = save_snapshot_json(snapshot)
        print(f"Updated {path.relative_to(ROOT)} (hn: {len(stories)} stories)")
        return 0

    if source == "repos":
        repos = fetch_github_rising(
            limit=int(config.get("github_trending_limit", 10)),
            days_back=int(config.get("github_trending_days_back", 7)),
            today=target_date,
        )
        if not repos:
            print("Error: no rising GitHub repos fetched.", file=sys.stderr)
            return 1
        snapshot["github_rising"] = repos
        snapshot["generated_at"] = now_utc
        if dry_run:
            print(f"[dry-run] repos {date_str}: {len(repos)} repos")
            return 0
        path = save_snapshot_json(snapshot)
        print(f"Updated {path.relative_to(ROOT)} (repos: {len(repos)} repos)")
        return 0

    if source == "releases":
        raw_releases = fetch_releases(list(config.get("tracked_releases", [])))
        if not raw_releases:
            print("Error: no releases fetched.", file=sys.stderr)
            return 1
        previous = load_previous_snapshot(date_str)
        releases = mark_new_releases(raw_releases, previous)
        if snapshot.get("releases") == releases:
            print("No release changes detected.")
            return 0
        snapshot["releases"] = releases
        snapshot["generated_at"] = now_utc
        if dry_run:
            print(f"[dry-run] releases {date_str}: {len(releases)} releases")
            return 0
        path = save_snapshot_json(snapshot)
        print(f"Updated {path.relative_to(ROOT)} (releases: {len(releases)} releases)")
        return 0

    if source == "archive":
        if dry_run:
            print(f"[dry-run] archive {date_str}")
            return 0
        md_path = write_archive_markdown(snapshot)
        print(f"Wrote {md_path.relative_to(ROOT)}")
        return 0

    if source == "readme":
        if dry_run:
            print(f"[dry-run] readme {date_str}")
            return 0
        readme_path = write_readme_file(snapshot)
        print(f"Updated {readme_path.relative_to(ROOT)}")
        return 0

    raise ValueError(f"Unsupported source: {source}")


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Generate the daily Tech & Dev Radar digest.")
    parser.add_argument("--date", help="Override snapshot date (YYYY-MM-DD, UTC).")
    parser.add_argument(
        "--source",
        choices=["all", "hn", "repos", "releases", "archive", "readme"],
        default="all",
        help="Run a single collector/render stage (default: all).",
    )
    parser.add_argument("--dry-run", action="store_true", help="Fetch and print summary without writing files.")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    target_date = (
        dt.date.fromisoformat(args.date)
        if args.date
        else dt.datetime.now(dt.timezone.utc).date()
    )
    config = load_config()

    if args.source != "all":
        try:
            return run_source(args.source, config, target_date, dry_run=args.dry_run)
        except Exception as exc:
            print(f"Error running source '{args.source}': {exc}", file=sys.stderr)
            return 1

    snapshot = build_snapshot(config, target_date)

    has_data = any(
        [
            snapshot["hacker_news"],
            snapshot["github_rising"],
            snapshot["releases"],
        ]
    )
    if not has_data:
        print("Error: all data sources failed. Nothing written.", file=sys.stderr)
        for err in snapshot["errors"]:
            print(f"  - {err}", file=sys.stderr)
        return 1

    if args.dry_run:
        print(
            f"[dry-run] {snapshot['date']}: "
            f"{len(snapshot['hacker_news'])} HN stories, "
            f"{len(snapshot['github_rising'])} rising repos, "
            f"{len(snapshot['releases'])} releases"
        )
        if snapshot["errors"]:
            for err in snapshot["errors"]:
                print(f"  warning: {err}")
        return 0

    json_path, md_path, readme_path = write_outputs(snapshot)
    print(f"Wrote {json_path.relative_to(ROOT)}")
    print(f"Wrote {md_path.relative_to(ROOT)}")
    print(f"Updated {readme_path.relative_to(ROOT)}")
    if snapshot["errors"]:
        for err in snapshot["errors"]:
            print(f"warning: {err}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
