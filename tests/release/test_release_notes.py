import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


EXTRACTOR = Path(__file__).resolve().parents[2] / "scripts" / "release-notes.py"
VALID_REF = "refs/tags/v1.2.3"


class ReleaseNotesTest(unittest.TestCase):
    def extract(self, changelog, ref=VALID_REF):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "CHANGELOG.md"
            path.write_bytes(changelog.encode("utf-8"))
            return subprocess.run(
                [sys.executable, str(EXTRACTOR), ref, str(path)],
                capture_output=True,
                encoding="utf-8",
                check=False,
            )

    def assert_error(self, result, message):
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(result.stdout, "")
        self.assertIn(message, result.stderr)

    def test_matching_section_through_eof(self):
        body = (
            "\n- Fix 2 × 3.\n\n### Details\n\n"
            "- Keep `$()`, `##` and `${{ github.ref }}` literal."
        )
        result = self.extract(
            "# Changelog\n\n## Unreleased\n- Future change.\n\n## v1.2.3\n" + body
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, body)

    def test_adjacent_sections(self):
        result = self.extract(
            "## v1.2.30\r\n- Not the requested version.\r\n"
            "## v1.2.3\r\n- Keep this.\r\n"
            "## Maintenance\r\n- Do not include this.\r\n"
            "## v1.2.2\r\n- Previous release.\r\n"
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, "- Keep this.\n")

    def test_missing_exact_heading(self):
        result = self.extract(
            "## Unreleased\n- Future change.\n"
            "### v1.2.3\n- Wrong heading level.\n"
            "## v1.2.3 \n- Not exact.\n"
            "## v1.2.30\n- Wrong version.\n"
        )
        self.assert_error(result, "missing exact heading '## v1.2.3'")

    def test_empty_section(self):
        for changelog in (
            "## v1.2.3",
            "## v1.2.3\n\n \t\n",
            "## v1.2.3\n\n## v1.2.2\n- Not release notes for v1.2.3.\n",
        ):
            with self.subTest(changelog=changelog):
                self.assert_error(self.extract(changelog), "section '## v1.2.3' is empty")

    def test_duplicate_exact_heading(self):
        result = self.extract(
            "## v1.2.3\n- First match.\n"
            "## v1.2.2\n- Another release.\n"
            "## v1.2.3\n- Second match.\n"
        )
        self.assert_error(result, "duplicate heading '## v1.2.3'")

    def test_invalid_refs(self):
        for ref in (
            "v1.2.3",
            "refs/heads/v1.2.3",
            "refs/tags/V1.2.3",
            "refs/tags/v1x2x3",
            "refs/tags/v1..3",
            "refs/tags/v1.2.3.4",
            "refs/tags/v1.2.3-rc.1",
            "refs/tags/v1.2.3+build",
            "refs/tags/v١.2.3",
            "refs/tags/v1.2.3\n",
        ):
            with self.subTest(ref=ref):
                self.assert_error(self.extract("## v1.2.3\n- Valid notes.\n", ref), "invalid ref")
