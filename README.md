# svg-diagram-qa

[![CI](https://github.com/zefangliu7-png/svg-diagram-qa/actions/workflows/ci.yml/badge.svg)](https://github.com/zefangliu7-png/svg-diagram-qa/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)

专注 **SVG 安全卫生、未渲染 LaTeX 泄漏与 `translate` 感知文本碰撞审查**的独立 Agent Skill，内置零依赖 Python 只读质检脚本 [`scripts/check_svg_hygiene.py`](./scripts/check_svg_hygiene.py)。

## 快速使用

```bash
python3 -B scripts/check_svg_hygiene.py <diagram.svg|page.html> --fail-on-overlap
```

完整检查规则见 [`SKILL.md`](./SKILL.md)。
