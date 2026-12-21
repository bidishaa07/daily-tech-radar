import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import radar  # noqa: E402


class RadarTests(unittest.TestCase):
    def test_escape_md_handles_pipes_and_newlines(self):
        self.assertEqual(radar.escape_md("a | b\nc\r\nd"), "a \\| b c  d")

    def test_truncate_respects_limit(self):
        self.assertEqual(radar.truncate("short", 20), "short")
        result = radar.truncate("a" * 30, 10)
        self.assertEqual(len(result), 10)
        self.assertTrue(result.endswith("…"))

    def test_mark_new_releases_detects_version_bump(self):
        previous = {
            "releases": [
                {"repo": "astral-sh/uv", "tag": "0.5.0"},
                {"repo": "vitejs/vite", "tag": "v6.0.0"},
            ]
        }
        current = [
            {"repo": "astral-sh/uv", "tag": "0.5.1"},
            {"repo": "vitejs/vite", "tag": "v6.0.0"},
            {"repo": "oven-sh/bun", "tag": "bun-v1.2.0"},
        ]
        marked = radar.mark_new_releases(current, previous)
        by_repo = {r["repo"]: r["is_new"] for r in marked}
        self.assertTrue(by_repo["astral-sh/uv"])
        self.assertFalse(by_repo["vitejs/vite"])
        self.assertFalse(by_repo["oven-sh/bun"])

    def test_render_daily_markdown_and_readme(self):
        snapshot = {
            "date": "2026-12-21",
            "generated_at": "2026-12-21 11:00 UTC",
            "hacker_news": [
                {
                    "id": 1,
                    "title": "Show HN: Example | Tool",
                    "url": "https://example.com",
                    "hn_url": "https://news.ycombinator.com/item?id=1",
                    "score": 123,
                    "comments": 45,
                    "by": "alice",
                }
            ],
            "github_rising": [
                {
                    "full_name": "org/repo",
                    "url": "https://github.com/org/repo",
                    "description": "A cool tool",
                    "language": "Python",
                    "stars": 1500,
                    "forks": 120,
                }
            ],
            "releases": [
                {
                    "repo": "astral-sh/uv",
                    "tag": "0.5.1",
                    "name": "0.5.1",
                    "url": "https://github.com/astral-sh/uv/releases/tag/0.5.1",
                    "published_date": "2026-12-20",
                    "is_new": True,
                }
            ],
            "errors": [],
        }

        md = radar.render_daily_markdown(snapshot)
        self.assertIn("# Daily Tech & Dev Radar — 2026-12-21", md)
        self.assertIn("Show HN: Example \\| Tool", md)
        self.assertIn("`NEW`", md)

        readme = radar.render_readme(
            snapshot,
            [
                {
                    "date": "2026-12-21",
                    "md_path": "archive/2026/2026-12-21.md",
                    "json_path": "data/2026/2026-12-21.json",
                    "hn_count": 1,
                    "repo_count": 1,
                    "new_releases": 1,
                }
            ],
            total_days=1,
        )
        self.assertIn("**Days archived:** `1`", readme)
        self.assertIn("**New releases today:** `1`", readme)
        self.assertIn("[2026-12-21](archive/2026/2026-12-21.md)", readme)

    def test_parse_args_source_option(self):
        args = radar.parse_args(["--source", "hn", "--dry-run"])
        self.assertEqual(args.source, "hn")
        self.assertTrue(args.dry_run)
        default_args = radar.parse_args([])
        self.assertEqual(default_args.source, "all")


if __name__ == "__main__":
    unittest.main()
