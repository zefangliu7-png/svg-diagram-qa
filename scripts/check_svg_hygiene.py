#!/usr/bin/env python3
"""Read-only hygiene checker for generated SVG diagrams and HTML files containing inline SVGs.

Uses only the Python standard library. Checks:
- Well-formed XML and strict numeric viewBox dimensions
- Absence of active script tags, foreignObject, embedded active elements,
  inline event handlers, animation href/event hijacks, unsafe CSS directives,
  and dangerous URI schemes or remote URLs on use/image elements
- Absence of duplicate element IDs inside an SVG
- Absence of raw unrendered LaTeX commands or brace-subscripts leaking into text nodes
- Non-empty visible drawable geometry (ignoring definitions inside defs/marker/pattern)
- Transform-aware text anchor collision detection (fails on severe collisions, warns on close labels)
"""

from __future__ import annotations

import argparse
import json
import math
import re
import sys
import xml.etree.ElementTree as ET
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

STRICT_NUM_RE = re.compile(r"^[+-]?(?:\d+(?:\.\d+)?|\.\d+)(?:[eE][+-]?\d+)?$")
COORD_NUM_RE = re.compile(r"^\s*([+-]?(?:\d+(?:\.\d+)?|\.\d+)(?:[eE][+-]?\d+)?)(px|pt)?\s*$", re.IGNORECASE)
TRANSLATE_CALL_RE = re.compile(r"translate\(\s*([^)]+)\)", re.IGNORECASE)
RAW_LATEX_RE = re.compile(
    r"(?:\\(?:dot|frac|sqrt|alpha|beta|gamma|delta|Delta|theta|Theta|phi|Phi|mu|pi|omega|Omega|"
    r"circ|text|mathrm|vec|hat|bar|times|cdot|pm|angle)\b|\$[^$\n]+\$|[A-Za-z]_\{[^}]+\})"
)
UNSAFE_STYLE_RE = re.compile(
    r"(?:@import|expression\s*\(|javascript\s*:|vbscript\s*:|url\(\s*['\"]?\s*(?:https?:|data:text/html))",
    re.IGNORECASE,
)
DISALLOWED_TAGS = {"script", "foreignobject", "iframe", "object", "embed", "meta", "base"}
ANIMATION_TAGS = {"animate", "set", "animatetransform", "animatemotion"}
NON_RENDERED_CONTAINERS = {"defs", "marker", "pattern", "clippath", "mask", "symbol"}
DRAWABLE_TAGS = {"path", "line", "rect", "circle", "ellipse", "polygon", "polyline", "use"}


def local_name(tag: str) -> str:
    return tag.rsplit("}", 1)[-1] if "}" in tag else tag


def parse_strict_number(value: str) -> float | None:
    if not STRICT_NUM_RE.match(value):
        return None
    return float(value)


def parse_coord(value: str | None) -> float | None:
    if value is None:
        return None
    m = COORD_NUM_RE.match(value)
    if not m:
        return None
    num = float(m.group(1))
    unit = (m.group(2) or "").lower()
    return num * (4.0 / 3.0) if unit == "pt" else num


def normalize_uri(value: str) -> str:
    # Strip whitespace and non-printable control characters ignored before URI scheme parsing.
    return "".join(ch for ch in value if not ch.isspace() and ch.isprintable()).lower()


def check_href(tag_lower: str, attr_val: str) -> str | None:
    norm = normalize_uri(attr_val)
    if norm.startswith(("javascript:", "vbscript:", "data:text/html", "data:image/svg+xml")):
        return f"Disallowed active URI in href on <{tag_lower}>: {attr_val!r}"
    if tag_lower in {"use", "image"} and norm.startswith(("http://", "https://", "//")):
        return f"Disallowed external remote href on <{tag_lower}>: {attr_val!r}"
    return None


class _InlineSvgExtractor(HTMLParser):
    """Extract top-level inline <svg> blocks from HTML while ignoring comments, <script>, and <style>."""

    def __init__(self, raw_html: str) -> None:
        super().__init__(convert_charrefs=False)
        self._raw = raw_html
        self._line_offsets = self._compute_line_offsets(raw_html)
        self._skip_tag: str | None = None
        self._svg_depth = 0
        self._svg_start: int | None = None
        self.svgs: list[str] = []

    @staticmethod
    def _compute_line_offsets(text: str) -> list[int]:
        offsets = [0]
        for line in text.splitlines(keepends=True):
            offsets.append(offsets[-1] + len(line))
        return offsets

    def _cur_offset(self) -> int:
        line, col = self.getpos()
        base = self._line_offsets[line - 1] if 0 < line <= len(self._line_offsets) else len(self._raw)
        return base + col

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        t = tag.lower()
        if self._skip_tag:
            return
        if self._svg_depth == 0 and t in {"script", "style"}:
            self._skip_tag = t
            return
        if t == "svg":
            if self._svg_depth == 0:
                self._svg_start = self._cur_offset()
            self._svg_depth += 1

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        t = tag.lower()
        if self._skip_tag:
            return
        if t == "svg" and self._svg_depth == 0:
            start = self._cur_offset()
            end = self._raw.find(">", start)
            if end != -1:
                self.svgs.append(self._raw[start : end + 1])

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if self._skip_tag:
            if t == self._skip_tag:
                self._skip_tag = None
            return
        if t == "svg" and self._svg_depth > 0:
            self._svg_depth -= 1
            if self._svg_depth == 0 and self._svg_start is not None:
                start = self._svg_start
                end_pos = self._cur_offset()
                close_gt = self._raw.find(">", end_pos)
                if close_gt != -1:
                    self.svgs.append(self._raw[start : close_gt + 1])
                self._svg_start = None


def extract_svgs(path: Path) -> tuple[list[str], str | None]:
    try:
        content = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        return [], f"Unable to read file as UTF-8: {exc}"
    if path.suffix.lower() == ".svg":
        return [content], None
    parser = _InlineSvgExtractor(content)
    parser.feed(content)
    return parser.svgs, None


def parse_translate(transform: str | None) -> tuple[float, float]:
    if not transform:
        return 0.0, 0.0
    dx, dy = 0.0, 0.0
    for m in TRANSLATE_CALL_RE.finditer(transform):
        parts = [tok for tok in re.split(r"[\s,]+", m.group(1).strip()) if tok]
        if not parts:
            continue
        x_val = parse_strict_number(parts[0])
        y_val = parse_strict_number(parts[1]) if len(parts) > 1 else 0.0
        if x_val is not None:
            dx += x_val
        if y_val is not None:
            dy += y_val
    return dx, dy


def inspect_svg(svg_text: str, index: int, overlap_px: float, severe_overlap_px: float, is_html: bool) -> dict[str, Any]:
    errors: list[str] = []
    warnings: list[str] = []

    try:
        root = ET.fromstring(svg_text)
    except ET.ParseError as exc:
        return {"index": index, "ok": False, "errors": [f"XML parse error: {exc}"], "warnings": []}

    if local_name(root.tag).lower() != "svg":
        errors.append(f"Root tag is <{local_name(root.tag)}>, expected <svg>.")

    view_box = root.attrib.get("viewBox")
    if view_box is None and is_html and "viewbox" in root.attrib:
        view_box = root.attrib["viewbox"]
        warnings.append("Found lowercase 'viewbox'; prefer canonical camelCase 'viewBox' for standalone SVG compatibility.")

    if not view_box:
        errors.append("Missing required 'viewBox' attribute.")
    else:
        raw_parts = [tok for tok in re.split(r"[\s,]+", view_box.strip()) if tok]
        nums = [parse_strict_number(tok) for tok in raw_parts]
        if len(nums) != 4 or any(p is None for p in nums) or nums[2] <= 0 or nums[3] <= 0:  # type: ignore[operator]
            errors.append(f"Invalid 'viewBox' value: {view_box!r}")

    seen_ids: set[str] = set()
    drawable_count = 0
    text_points: list[tuple[float, float, str]] = []

    def walk(elem: ET.Element, tx: float, ty: float, in_non_rendered: bool) -> None:
        nonlocal drawable_count
        tag = local_name(elem.tag)
        tag_lower = tag.lower()
        dt_x, dt_y = parse_translate(elem.attrib.get("transform"))
        cur_x, cur_y = tx + dt_x, ty + dt_y
        non_rendered = in_non_rendered or (tag_lower in NON_RENDERED_CONTAINERS)

        if tag_lower in DISALLOWED_TAGS:
            errors.append(f"Disallowed <{tag}> element found inside SVG.")

        if tag_lower == "style":
            css_text = "".join(elem.itertext())
            if UNSAFE_STYLE_RE.search(css_text):
                errors.append("Disallowed active or remote directive inside <style>.")

        if tag_lower in ANIMATION_TAGS:
            target_attr = (elem.attrib.get("attributeName") or "").strip().lower()
            if target_attr in {"href", "xlink:href"} or target_attr.startswith("on"):
                errors.append(f"Disallowed animation target '{target_attr}' on <{tag}>.")
            for val_attr in ("to", "from", "values"):
                val = elem.attrib.get(val_attr)
                if val and normalize_uri(val).startswith(("javascript:", "vbscript:", "data:text/html")):
                    errors.append(f"Disallowed active URI in '{val_attr}' on <{tag}>.")

        for attr_name, attr_val in elem.attrib.items():
            aname = local_name(attr_name).lower()
            if aname.startswith("on"):
                errors.append(f"Disallowed inline event handler '{aname}' on <{tag}>.")
            if aname == "href":
                href_err = check_href(tag_lower, attr_val)
                if href_err:
                    errors.append(href_err)
            if aname == "style" and UNSAFE_STYLE_RE.search(attr_val):
                errors.append(f"Disallowed active or remote CSS in inline style on <{tag}>.")

        elem_id = elem.attrib.get("id")
        if elem_id:
            if elem_id in seen_ids:
                errors.append(f"Duplicate element id '{elem_id}'.")
            seen_ids.add(elem_id)

        if not non_rendered and tag_lower in DRAWABLE_TAGS:
            drawable_count += 1

        if not non_rendered and tag_lower == "text":
            full_text = "".join(elem.itertext()).strip()
            if full_text and RAW_LATEX_RE.search(full_text):
                errors.append(f"Unrendered raw LaTeX command or brace subscript in <text>: {full_text!r}")
            raw_x = elem.attrib.get("x")
            raw_y = elem.attrib.get("y")
            x = 0.0 if raw_x is None else parse_coord(raw_x)
            y = 0.0 if raw_y is None else parse_coord(raw_y)
            if x is not None and y is not None and full_text:
                text_points.append((cur_x + x, cur_y + y, full_text))

        for child in elem:
            walk(child, cur_x, cur_y, non_rendered)

    walk(root, 0.0, 0.0, False)

    if drawable_count < 2:
        warnings.append(f"Very low visible geometric primitive count ({drawable_count}); verify diagram is not an empty frame.")

    for i in range(len(text_points)):
        x1, y1, t1 = text_points[i]
        for j in range(i + 1, len(text_points)):
            x2, y2, t2 = text_points[j]
            dist = math.hypot(x1 - x2, y1 - y2)
            if dist < severe_overlap_px:
                errors.append(
                    f"Severe label collision ({dist:.1f}px < {severe_overlap_px}px): {t1!r} at ({x1:.1f},{y1:.1f}) vs {t2!r} at ({x2:.1f},{y2:.1f})"
                )
            elif dist < overlap_px:
                warnings.append(
                    f"Potential label overlap ({dist:.1f}px < {overlap_px}px): {t1!r} at ({x1:.1f},{y1:.1f}) vs {t2!r} at ({x2:.1f},{y2:.1f})"
                )

    return {
        "index": index,
        "ok": not errors,
        "drawablePrimitives": drawable_count,
        "textLabels": len(text_points),
        "errors": errors,
        "warnings": warnings,
    }


def inspect_file(path: Path, overlap_px: float, severe_overlap_px: float) -> dict[str, Any]:
    if not path.is_file():
        return {"file": str(path), "ok": False, "svgs": [], "errors": ["File does not exist."]}
    svgs, read_err = extract_svgs(path)
    if read_err:
        return {"file": str(path), "ok": False, "svgs": [], "errors": [read_err]}
    if not svgs:
        return {"file": str(path), "ok": False, "svgs": [], "errors": ["No <svg> elements found."]}
    is_html = path.suffix.lower() in {".html", ".htm"}
    results = [inspect_svg(svg, idx + 1, overlap_px, severe_overlap_px, is_html) for idx, svg in enumerate(svgs)]
    return {
        "file": str(path),
        "ok": all(r["ok"] for r in results),
        "svgCount": len(results),
        "svgs": results,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Validate SVG hygiene in .svg or .html files.")
    parser.add_argument("files", nargs="+", help="One or more .svg or .html files.")
    parser.add_argument("--overlap-px", type=float, default=10.0, help="Warn if two text anchors are closer than this distance (px).")
    parser.add_argument("--severe-overlap-px", type=float, default=4.0, help="Fail if two text anchors are closer than this distance (px).")
    parser.add_argument("--fail-on-overlap", action="store_true", help="Promote all overlap warnings (< --overlap-px) to errors.")
    parser.add_argument("--format", choices=("text", "json"), default="text", help="Output format.")
    args = parser.parse_args(argv)

    severe = args.overlap_px if args.fail_on_overlap else args.severe_overlap_px
    reports = [inspect_file(Path(f).resolve(), args.overlap_px, severe) for f in args.files]
    all_ok = all(r["ok"] for r in reports)

    if args.format == "json":
        print(json.dumps({"ok": all_ok, "reports": reports}, ensure_ascii=False, indent=2))
    else:
        for rep in reports:
            status = "PASS" if rep["ok"] else "FAIL"
            print(f"[{status}] {rep['file']} ({rep.get('svgCount', 0)} SVG(s))")
            for err in rep.get("errors", []):
                print(f"  ERROR: {err}")
            for s in rep.get("svgs", []):
                for err in s["errors"]:
                    print(f"  SVG #{s['index']} ERROR: {err}")
                for warn in s["warnings"]:
                    print(f"  SVG #{s['index']} WARN:  {warn}")

    return 0 if all_ok else 1


if __name__ == "__main__":
    sys.exit(main())
