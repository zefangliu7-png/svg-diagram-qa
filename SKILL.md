---
name: svg-diagram-qa
description: >-
  Audit and sanitize standalone .svg diagrams and inline SVGs inside .html files
  using a zero-dependency read-only Python checker. Detects XSS vectors (script,
  foreignObject, inline event handlers, dangerous URIs, animation href hijacks,
  unsafe CSS), malformed viewBox, duplicate IDs, raw unrendered LaTeX leaks,
  empty frames, and transform-aware text-label collisions. Use when verifying
  generated SVG diagrams before shipping. Not for authoring SVG compilers.
---

# SVG Security Hygiene & Label-Collision QA

对独立 `.svg` 文件及 `.html` 内联 SVG 执行零依赖只读安全卫生与视觉碰撞检查，提前拦截 XSS 风险、未渲染 LaTeX 泄漏、空导线框与文字标注重叠。

## 使用方法

```bash
# 检查单个或多个 .svg / .html 文件（严重碰撞 < 4px 失败，近距 < 10px 告警）
python3 -B <skill-dir>/scripts/check_svg_hygiene.py <file.svg|file.html> --format json

# 严格模式：把所有 < --overlap-px 的标签近距告警升级为失败
python3 -B <skill-dir>/scripts/check_svg_hygiene.py <file.svg> --fail-on-overlap --overlap-px 10
```

## 7 项自动化检查内容

1. **安全提取内联 SVG**：对 `.html` 使用标准 `html.parser` 按深度提取顶层 `<svg>`，自动忽略 HTML 注释、`<script>` 与 `<style>` 中的伪代码字符串。
2. **XML 与严格 `viewBox`**：验证良好格式 XML，且 `viewBox` 为 4 个严格数值（支持科学计数法，拒绝 `200px` 等非法单位后缀，宽高必须 `> 0`）。
3. **主动内容与 XSS 拦截**：阻断 `<script>`、`<foreignObject>`、`<iframe>`、`<object>`、`<embed>`、`<meta>`、`<base>`、所有 `on*` 事件属性、`<animate>`/`<set>` 指向 `href`/`on*` 的劫持、`<style>` 中 `@import`/`expression`/`javascript:`/远程 `url(...)`，以及经空白/控制字符混淆后的 `javascript:`/`vbscript:`/`data:text/html`/`data:image/svg+xml` 与 `<use>`/`<image>` 外链。
4. **重复 ID 拦截**：确保单个 SVG 内所有 `id` 唯一（防止 `<marker>`/`<pattern>` 引用错乱）。
5. **未渲染 LaTeX 泄漏检测**：检测 `<text>` 中残留的 `\dot`、`\frac`、`\alpha`、`\phi`、`\circ`、`$...$` 及花括号下标 `I_{1}`。
6. **空画布检测**：排除 `<defs>`/`<marker>`/`<pattern>`/`<clipPath>`/`<symbol>` 内部定义后统计真实可见几何图元数，防止空线框漏过。
7. **`translate` 感知文本碰撞检测**：沿父级 `<g transform="translate(...)">` 累加偏移量计算真实文本坐标，`< 4px` 判定严重碰撞直接失败，`< 10px` 输出近距重叠告警。

## 验收门控

- [ ] `check_svg_hygiene.py` 返回退出码 `0`（零安全错误、零未渲染 LaTeX 泄漏、零严重标签碰撞）。
- [ ] 对所有近距重叠告警完成人工坐标核查或调大间距。
