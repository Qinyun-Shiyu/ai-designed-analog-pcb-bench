"""Dependency-free SVG Bode/Phase/CMRR plot generator and Markdown/HTML visual report builder."""

from __future__ import annotations

import html
import math
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple


def _svg_polyline(pts: Sequence[Tuple[float, float]], color: str, width: float = 2.0, dash: str = "") -> str:
    if len(pts) < 2:
        return ""
    coord_str = " ".join(f"{x:.1f},{y:.1f}" for x, y in pts)
    dash_attr = f' stroke-dasharray="{dash}"' if dash else ""
    return f'<polyline fill="none" stroke="{color}" stroke-width="{width}"{dash_attr} points="{coord_str}" />'


def render_logx_svg(
    out_path: Path,
    title: str,
    y_label: str,
    series: Sequence[Dict[str, object]],
    y_min: Optional[float] = None,
    y_max: Optional[float] = None,
    hlines: Sequence[Tuple[float, str, str]] = (),
    vlines: Sequence[Tuple[float, str, str]] = (),
) -> Optional[str]:
    """Render a clean log-frequency SVG chart with zero third-party dependencies."""
    all_x: List[float] = []
    all_y: List[float] = []
    for s in series:
        for x, y in s.get("points", []):  # type: ignore[union-attr]
            if x is not None and y is not None and x > 0 and math.isfinite(x) and math.isfinite(y):
                all_x.append(float(x))
                all_y.append(float(y))
    if len(all_x) < 2:
        return None

    lx_min = math.floor(math.log10(min(all_x)))
    lx_max = math.ceil(math.log10(max(all_x)))
    if lx_max <= lx_min:
        lx_max = lx_min + 1

    ymin = min(all_y) if y_min is None else float(y_min)
    ymax = max(all_y) if y_max is None else float(y_max)
    if ymax - ymin < 1e-6:
        ymin -= 1.0
        ymax += 1.0
    else:
        pad = 0.08 * (ymax - ymin)
        if y_min is None:
            ymin -= pad
        if y_max is None:
            ymax += pad

    W, H = 820, 420
    ML, MR, MT, MB = 78, 30, 48, 62
    PW, PH = W - ML - MR, H - MT - MB

    def sx(f: float) -> float:
        return ML + (math.log10(f) - lx_min) / (lx_max - lx_min) * PW

    def sy(y: float) -> float:
        return MT + (ymax - y) / (ymax - ymin) * PH

    elems: List[str] = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}">',
        '<rect width="100%" height="100%" fill="#ffffff"/>',
        f'<rect x="{ML}" y="{MT}" width="{PW}" height="{PH}" fill="#fafbfd" stroke="#cbd5e1" stroke-width="1"/>',
        f'<text x="{W/2:.1f}" y="28" text-anchor="middle" font-family="sans-serif" font-size="16" font-weight="bold" fill="#0f172a">{html.escape(title)}</text>',
    ]

    # Log-X vertical grid & decade labels
    for dec in range(lx_min, lx_max + 1):
        f_dec = 10.0 ** dec
        gx = sx(f_dec)
        elems.append(f'<line x1="{gx:.1f}" y1="{MT}" x2="{gx:.1f}" y2="{MT+PH}" stroke="#e2e8f0" stroke-width="1"/>')
        lbl = f"{f_dec/1e6:g}M" if f_dec >= 1e6 else (f"{f_dec/1e3:g}k" if f_dec >= 1e3 else f"{f_dec:g}")
        elems.append(f'<text x="{gx:.1f}" y="{MT+PH+20}" text-anchor="middle" font-family="sans-serif" font-size="11" fill="#475569">{lbl}</text>')
        if dec < lx_max:
            for mult in (2, 3, 5):
                gm = sx(mult * f_dec)
                elems.append(f'<line x1="{gm:.1f}" y1="{MT}" x2="{gm:.1f}" y2="{MT+PH}" stroke="#f1f5f9" stroke-width="1"/>')

    # Linear Y grid
    n_yticks = 6
    for i in range(n_yticks + 1):
        yv = ymin + i * (ymax - ymin) / n_yticks
        gy = sy(yv)
        elems.append(f'<line x1="{ML}" y1="{gy:.1f}" x2="{ML+PW}" y2="{gy:.1f}" stroke="#e2e8f0" stroke-width="1"/>')
        elems.append(f'<text x="{ML-10}" y="{gy+4:.1f}" text-anchor="end" font-family="sans-serif" font-size="11" fill="#475569">{yv:.2f}</text>')

    # Reference lines
    for yv, lbl, col in hlines:
        if ymin <= yv <= ymax:
            gy = sy(yv)
            elems.append(f'<line x1="{ML}" y1="{gy:.1f}" x2="{ML+PW}" y2="{gy:.1f}" stroke="{col}" stroke-width="1.2" stroke-dasharray="5,4"/>')
            elems.append(f'<text x="{ML+PW-4}" y="{gy-4:.1f}" text-anchor="end" font-family="sans-serif" font-size="10" fill="{col}">{html.escape(lbl)}</text>')

    for xv, lbl, col in vlines:
        if 10 ** lx_min <= xv <= 10 ** lx_max:
            gx = sx(xv)
            elems.append(f'<line x1="{gx:.1f}" y1="{MT}" x2="{gx:.1f}" y2="{MT+PH}" stroke="{col}" stroke-width="1.2" stroke-dasharray="5,4"/>')
            elems.append(f'<text x="{gx+4:.1f}" y="{MT+14}" font-family="sans-serif" font-size="10" fill="{col}">{html.escape(lbl)}</text>')

    # Data series
    legend_items: List[Tuple[str, str]] = []
    for s in series:
        color = str(s.get("color", "#2563eb"))
        dash = str(s.get("dash", ""))
        label = str(s.get("label", ""))
        pts_xy = [
            (sx(float(x)), sy(float(y)))
            for x, y in s.get("points", [])  # type: ignore[union-attr]
            if x is not None and y is not None and x > 0 and math.isfinite(x) and math.isfinite(y)
        ]
        elems.append(_svg_polyline(pts_xy, color=color, width=2.0, dash=dash))
        if not dash:
            for px, py in pts_xy:
                elems.append(f'<circle cx="{px:.1f}" cy="{py:.1f}" r="3.2" fill="{color}" stroke="#ffffff" stroke-width="0.8"/>')
        if label:
            legend_items.append((label, color))

    # Axis titles
    elems.append(f'<text x="{ML+PW/2:.1f}" y="{H-14}" text-anchor="middle" font-family="sans-serif" font-size="12" fill="#334155">Frequency (Hz)</text>')
    elems.append(
        f'<text x="20" y="{MT+PH/2:.1f}" text-anchor="middle" font-family="sans-serif" font-size="12" fill="#334155" transform="rotate(-90 20 {MT+PH/2:.1f})">{html.escape(y_label)}</text>'
    )

    # Legend
    lx = ML + 12
    ly = MT + 18
    for label, color in legend_items:
        elems.append(f'<rect x="{lx}" y="{ly-8}" width="12" height="3" fill="{color}"/>')
        elems.append(f'<text x="{lx+18}" y="{ly-3}" font-family="sans-serif" font-size="11" fill="#1e293b">{html.escape(label)}</text>')
        ly += 16

    elems.append("</svg>")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text("\n".join(elems), encoding="utf-8")
    return out_path.name


def write_run_reports(run_dir: Path, payload: Dict[str, object]) -> Tuple[Path, Path]:
    """Write Markdown (report.md) and standalone HTML (report.html) visual summaries."""
    run_dir = Path(run_dir)
    md_lines: List[str] = []
    meta = payload.get("meta", {})
    title = f"Bench Report — {payload.get('test_id', 'T1-T8')}"
    md_lines.append(f"# {title}")
    md_lines.append("")
    md_lines.append(f"- **Timestamp**: `{meta.get('timestamp', '')}`")
    md_lines.append(f"- **Screenshots**: `{meta.get('screenshot_mode', 'all')}` (avg={meta.get('shot_avg', 8)}, settle={meta.get('shot_settle_s', 1.0)}s)")
    md_lines.append(f"- **Mock Mode**: `{meta.get('mock', False)}`")
    md_lines.append(f"- **DG1022U**: `{meta.get('dg_idn', 'N/A')}`")
    md_lines.append(f"- **DS1104Z**: `{meta.get('sc_idn', 'N/A')}`")
    md_lines.append("")

    checks = payload.get("checks", [])
    if checks:
        md_lines.append("## Spec Verification")
        md_lines.append("")
        md_lines.append("| Check | Measured | Spec | Result |")
        md_lines.append("|---|---|---|---|")
        for ck in checks:
            badge = "PASS" if ck.get("pass") else ("INFO" if ck.get("pass") is None else "FAIL")
            md_lines.append(
                f"| {ck.get('name', '')} | `{ck.get('measured', '')}` | {ck.get('spec', '')} | **{badge}** |"
            )
        md_lines.append("")

    plots = payload.get("plots", [])
    if plots:
        md_lines.append("## Sweep Plots")
        md_lines.append("")
        for p in plots:
            rel = p.get("rel_path", "")
            md_lines.append(f"### {p.get('title', rel)}")
            md_lines.append(f"![{p.get('title', rel)}]({rel})")
            md_lines.append("")

    shots = payload.get("screenshots", [])
    if shots:
        md_lines.append("## Oscilloscope Screenshots (DS1104Z)")
        md_lines.append("")
        for sh in shots:
            rel = sh.get("rel_path", sh.get("filename", ""))
            lbl = sh.get("label", sh.get("filename", ""))
            md_lines.append(f"### {lbl}")
            md_lines.append(f"![{lbl}]({rel})")
            md_lines.append("")

    md_path = run_dir / "report.md"
    md_path.write_text("\n".join(md_lines), encoding="utf-8")

    # Simple HTML gallery for one-click visual review in Windows browser
    html_parts = [
        "<!doctype html><html><head><meta charset='utf-8'>",
        f"<title>{html.escape(title)}</title>",
        "<style>body{font-family:system-ui,sans-serif;max-width:1180px;margin:24px auto;padding:0 16px;color:#0f172a;background:#f8fafc}"
        "table{border-collapse:collapse;width:100%;background:#fff;margin:12px 0}th,td{border:1px solid #cbd5e1;padding:8px 10px;text-align:left}"
        "th{background:#f1f5f9}.pass{color:#15803d;font-weight:700}.fail{color:#b91c1c;font-weight:700}.info{color:#0369a1;font-weight:700}"
        ".grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(360px,1fr));gap:16px}"
        ".card{background:#fff;border:1px solid #e2e8f0;border-radius:8px;padding:12px}.card img{width:100%;height:auto;border-radius:4px}</style>",
        "</head><body>",
        f"<h1>{html.escape(title)}</h1>",
        f"<p><b>Time:</b> {html.escape(str(meta.get('timestamp', '')))} | "
        f"<b>Screenshots:</b> {html.escape(str(meta.get('screenshot_mode', 'all')))} | "
        f"<b>Mock:</b> {html.escape(str(meta.get('mock', False)))}</p>",
    ]
    if checks:
        html_parts.append("<h2>Spec Verification</h2><table><tr><th>Check</th><th>Measured</th><th>Spec</th><th>Result</th></tr>")
        for ck in checks:
            cls = "pass" if ck.get("pass") else ("info" if ck.get("pass") is None else "fail")
            txt = "PASS" if ck.get("pass") else ("INFO" if ck.get("pass") is None else "FAIL")
            html_parts.append(
                f"<tr><td>{html.escape(str(ck.get('name','')))}</td>"
                f"<td><code>{html.escape(str(ck.get('measured','')))}</code></td>"
                f"<td>{html.escape(str(ck.get('spec','')))}</td>"
                f"<td class='{cls}'>{txt}</td></tr>"
            )
        html_parts.append("</table>")
    if plots:
        html_parts.append("<h2>Sweep Plots</h2><div class='grid'>")
        for p in plots:
            rel = html.escape(str(p.get("rel_path", "")))
            t = html.escape(str(p.get("title", rel)))
            html_parts.append(f"<div class='card'><h4>{t}</h4><img src='{rel}' alt='{t}'/></div>")
        html_parts.append("</div>")
    if shots:
        html_parts.append("<h2>Oscilloscope Screenshots</h2><div class='grid'>")
        for sh in shots:
            rel = html.escape(str(sh.get("rel_path", sh.get("filename", ""))))
            lbl = html.escape(str(sh.get("label", sh.get("filename", ""))))
            html_parts.append(f"<div class='card'><h4>{lbl}</h4><img src='{rel}' alt='{lbl}'/></div>")
        html_parts.append("</div>")
    html_parts.append("</body></html>")
    html_path = run_dir / "report.html"
    html_path.write_text("\n".join(html_parts), encoding="utf-8")
    return md_path, html_path
