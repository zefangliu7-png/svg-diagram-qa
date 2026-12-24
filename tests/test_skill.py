#!/usr/bin/env python3
"""Self-contained CI test suite for this standalone Agent Skill repository."""

from __future__ import annotations

import ast
import re
import sys
import unittest
from pathlib import Path

sys.dont_write_bytecode = True

ROOT = Path(__file__).resolve().parent.parent
LINK_RE = re.compile(r"\[[^\]]*\]\(([^)]+)\)")
ABS_PATH_RE = re.compile(r"(?:/Users/[A-Za-z0-9._-]+/|/home/[A-Za-z0-9._-]+/|C:\\Users\\[A-Za-z0-9._-]+\\)")


class TestSkillStructure(unittest.TestCase):
    def test_frontmatter_and_line_budget(self) -> None:
        raw = (ROOT / "SKILL.md").read_text(encoding="utf-8")
        lines = raw.splitlines()
        self.assertTrue(raw.startswith("---\n"))
        self.assertLessEqual(len(lines), 220)
        end = lines.index("---", 1)
        fm = "\n".join(lines[1:end])
        m = re.search(r"^name:\s*([a-z0-9-]+)\s*$", fm, re.MULTILINE)
        self.assertIsNotNone(m, "Missing kebab-case name in frontmatter")
        self.assertEqual(m.group(1), ROOT.name)
        self.assertIn("description:", fm)

    def test_relative_links_and_references_coverage(self) -> None:
        linked: set[Path] = set()
        for md in sorted(ROOT.rglob("*.md")):
            text = re.sub(r"```[\s\S]*?```", "", md.read_text(encoding="utf-8"))
            self.assertIsNone(ABS_PATH_RE.search(text), f"Personal path in {md}")
            for target in LINK_RE.findall(text):
                t = target.strip().split("#", 1)[0].split("?", 1)[0]
                if not t or re.match(r"^[A-Za-z][A-Za-z0-9+.-]*:", t):
                    continue
                resolved = (md.parent / t).resolve()
                resolved.relative_to(ROOT.resolve())
                self.assertTrue(resolved.exists(), f"Broken link {target} in {md}")
                if md.resolve() == (ROOT / "SKILL.md").resolve():
                    linked.add(resolved)
        refs = ROOT / "references"
        if refs.is_dir():
            for ref in sorted(refs.rglob("*.md")):
                self.assertIn(ref.resolve(), linked, f"Unlinked reference: {ref}")

    def test_python_files_parse_cleanly(self) -> None:
        for py in sorted(ROOT.rglob("*.py")):
            src = py.read_text(encoding="utf-8")
            self.assertIsNone(ABS_PATH_RE.search(src), f"Personal path in {py}")
            ast.parse(src, filename=str(py))


class TestSvgHygieneScript(unittest.TestCase):
    def test_clean_svg_passes_and_evil_svg_fails(self) -> None:
        import tempfile
        sys.path.insert(0, str(ROOT / "scripts"))
        import check_svg_hygiene as mod
        with tempfile.TemporaryDirectory() as tmp:
            good = Path(tmp) / "ok.svg"
            good.write_text('<svg viewBox="0 0 200 120" xmlns="http://www.w3.org/2000/svg"><rect x="10" y="10" width="80" height="40"/><line x1="90" y1="30" x2="150" y2="30"/><text x="50" y="34">R</text><text x="155" y="34">I</text></svg>', encoding="utf-8")
            rep = mod.inspect_file(good, 10.0, 10.0)
            self.assertTrue(rep["ok"], rep)
            bad = Path(tmp) / "evil.svg"
            bad.write_text(r'<svg viewBox="0 0 100 100"><foreignObject><iframe src="https://evil.test"/></foreignObject><text x="10" y="10">\phi</text></svg>', encoding="utf-8")
            rep2 = mod.inspect_file(bad, 10.0, 4.0)
            self.assertFalse(rep2["ok"])


if __name__ == "__main__":
    unittest.main()
