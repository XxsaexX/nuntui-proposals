"""Nuntui Proposal (PROPUESTA) builder.

Reads a proposal config (JSON) and emits a styled HTML + a PDF rendered via
Microsoft Edge headless. Same cream/navy/monospace template as nuntui-contract
but with PROPUESTA branding on the cover/header, Spanish default clause text,
and a *flexible* page list — proposals frequently omit sections that contracts
require (Preconditions, IP, Timeline), so the page sequence is configurable.

Usage:
    python build_proposal.py path/to/proposal.json [--out DIR]

Outputs land in <out>/<basename>/ as <basename>.{json,html,pdf} (the JSON sidecar
is copied alongside the rendered files so the project folder is self-contained).
If --out is omitted, the parent dir defaults to ~/Desktop/NUNTUI/proposals/
(or config.output.dir).
"""

from __future__ import annotations

import argparse
import base64
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any, Callable

SCRIPT_DIR = Path(__file__).resolve().parent
SKILL_DIR = SCRIPT_DIR.parent
ASSETS_DIR = SKILL_DIR / "assets"
DEFAULT_LOGO = ASSETS_DIR / "nuntui-logo-vertical-dark.png"


# --------------------------------------------------------------------------
# Tiny HTML helpers (same shape as nuntui-contract)
# --------------------------------------------------------------------------

def esc(s: Any) -> str:
    if s is None:
        return ""
    return (str(s)
            .replace("&", "&amp;")
            .replace("<", "&lt;")
            .replace(">", "&gt;"))


def md_inline(s: str) -> str:
    if not s:
        return ""
    import re
    s = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", s)
    s = re.sub(r"(?<!\*)\*([^*\n]+?)\*(?!\*)", r"<em>\1</em>", s)
    s = re.sub(r"`([^`]+?)`", r"<code>\1</code>", s)
    return s


import re as _re
_INLINE_ALLOWLIST = _re.compile(
    r'</?(?:strong|em|u|br)\s*/?>'
    r'|<span\s+style="font-family:[^"<>]{1,80}"\s*>'
    r'|</span>',
    _re.IGNORECASE,
)


def esc_keep_inline(s: Any) -> str:
    """Escape HTML but preserve a small allowlist of inline tags.

    Allows toolbar-injected <strong>, <em>, <u>, <br/>, and
    <span style="font-family: ..."> wrappers to render in the output,
    while still escaping everything else for safety.
    """
    if s is None:
        return ""
    text = str(s)
    saved: list[str] = []

    def _save(m: "_re.Match[str]") -> str:
        saved.append(m.group(0))
        return f"\x00INLINE{len(saved) - 1}\x00"

    text = _INLINE_ALLOWLIST.sub(_save, text)
    text = text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    for i, tag in enumerate(saved):
        text = text.replace(f"\x00INLINE{i}\x00", tag)
    return text


def rich(s: Any) -> str:
    return md_inline(esc_keep_inline(s))


def letter_spaced(s: str) -> str:
    return "&nbsp;".join(s)


def bullets(items: list[Any]) -> str:
    if not items:
        return ""
    lis = "\n".join(f"<li>{rich(i)}</li>" for i in items)
    return f"<ul>\n{lis}\n</ul>"


def numbered(items: list[Any]) -> str:
    if not items:
        return ""
    lis = "\n".join(f"<li>{rich(i)}</li>" for i in items)
    return f'<ol class="scope-list">\n{lis}\n</ol>'


def kv_grid(pairs: list[tuple[str, Any]]) -> str:
    cells = "".join(
        f'<span class="k">{esc(k)}</span><span class="v">{rich(v)}</span>'
        for k, v in pairs
    )
    return f'<div class="kv">{cells}</div>'


def field(key: str, value: Any) -> str:
    return (
        f'<div class="field">'
        f'<span class="field-key">{esc(key)}</span>'
        f'<span class="field-val">{rich(value)}</span>'
        f'</div>'
    )


def table_html(spec: Any) -> str:
    """Render one bordered data table: optional title, header columns, body
    rows (each a list of cells), and an optional highlighted total row.

    spec = {
      "title":   "Redes Sociales (A)",
      "columns": ["Producto", "Duración", "Precio"],
      "rows":    [["1 video", "8 seg", "€ 72,99"], ...],
      "total":   {"label": "TOTAL", "value": "€156,92"}   # optional
    }
    """
    if not isinstance(spec, dict):
        return ""
    cols  = spec.get("columns") or []
    rows  = spec.get("rows") or []
    title = spec.get("title", "")
    total = spec.get("total")

    thead = ""
    if cols:
        ths = "".join(f"<th>{rich(c)}</th>" for c in cols)
        thead = f"<thead><tr>{ths}</tr></thead>"

    ncol = max(1, len(cols))
    body = ""
    for r in rows:
        cells = r if isinstance(r, list) else [r]
        tds = "".join(f"<td>{rich(c)}</td>" for c in cells)
        body += f"<tr>{tds}</tr>"
    if isinstance(total, dict) and (total.get("label") or total.get("value")):
        label = rich(total.get("label", "TOTAL"))
        value = rich(total.get("value", ""))
        if ncol >= 2:
            body += (f'<tr class="total"><td colspan="{ncol - 1}">{label}</td>'
                     f'<td class="col-price">{value}</td></tr>')
        else:
            body += f'<tr class="total"><td>{label} {value}</td></tr>'

    title_html = f'<div class="data-table-title">{rich(title)}</div>' if title else ""
    return f'{title_html}<table class="data-table">{thead}<tbody>{body}</tbody></table>'


# --------------------------------------------------------------------------
# CSS (identical to nuntui-contract, including the 250mm frame lock)
# --------------------------------------------------------------------------

CSS = r"""
:root {
  --cream: #ece5d2;
  --navy: #1c2c40;
  --navy-soft: #2a3a4f;
  --rule: #1c2c40;
}

@page { size: A4 portrait; margin: 0; }
* { box-sizing: border-box; }

html, body {
  margin: 0; padding: 0;
  background: var(--cream); color: var(--navy);
  font-family: 'Courier Prime', 'Courier New', 'Courier', monospace;
  font-size: 9.2pt; line-height: 1.38;
  -webkit-font-smoothing: antialiased;
}

.page {
  position: relative;
  width: 210mm; height: 297mm;
  padding: 18mm 18mm 16mm 18mm;
  background: var(--cream);
  page-break-after: always;
  overflow: hidden;
}
.page:last-child { page-break-after: auto; }

/* Browser preview: dark backdrop, two-up paginated layout like a PDF reader.
   Print/PDF rendering is unaffected (Edge headless uses print media). */
@media screen {
  html { background: #2b2b2b; }
  body {
    background: #2b2b2b;
    padding: 24px 24px 48px;
    display: flex;
    flex-wrap: wrap;
    align-items: flex-start;
    justify-content: center;
    gap: 20px;
    min-height: 100vh;
  }
  .page {
    flex: 0 0 auto;
    box-shadow: 0 6px 28px rgba(0, 0, 0, 0.55);
    page-break-after: auto;
  }
}

.runhead {
  position: absolute; top: 12mm; left: 18mm; right: 18mm;
  display: flex; justify-content: space-between;
  font-size: 8.5pt; letter-spacing: 0.34em; color: var(--navy);
}
.runhead .l, .runhead .r { font-weight: 600; }
.runhead .r { color: #2a3a52; }

.pagenum {
  position: absolute; bottom: 10mm; left: 0; right: 0;
  text-align: center; font-size: 9pt; letter-spacing: 0.18em; color: var(--navy);
}

/* ---------- Cover ---------- */
.cover { display: flex; flex-direction: column; align-items: center; }
.cover .runhead { top: 22mm; }
.cover-title {
  margin-top: 38mm;
  font-family: 'Helvetica Neue', 'Arial', sans-serif;
  font-weight: 700; font-size: 30pt; letter-spacing: 0.42em; color: var(--navy);
}
.cover-logo { margin-top: 18mm; width: 92mm; height: auto; }
.cover-project {
  margin-top: 26mm;
  font-family: 'Helvetica Neue', 'Arial', sans-serif;
  font-weight: 700; font-size: 19pt; letter-spacing: 0.34em; color: var(--navy);
  text-align: center; line-height: 1.5;
}

/* ---------- Content boxes (locked 250mm height) ---------- */
.frame {
  margin-top: 6mm;
  border: 1.1px solid var(--rule);
  padding: 7mm 8mm 7mm 8mm;
  height: 250mm;
}

.row {
  display: grid; grid-template-columns: 38mm 1fr; gap: 7mm; padding: 3mm 0;
}
.row-label { font-weight: 700; letter-spacing: 0.06em; color: var(--navy); }
.row-label .qual {
  display: block; font-weight: 400; letter-spacing: 0.04em;
  margin-top: 2mm; color: var(--navy);
}

.row-body { color: var(--navy); }
.row-body p { margin: 0 0 2mm 0; }
.row-body ul { margin: 1mm 0 2mm 0; padding-left: 5mm; }
.row-body ol { margin: 1mm 0 2mm 0; padding-left: 5mm; }
.row-body li { margin: 0.4mm 0; }
.row-body .field { margin: 0 0 2.2mm 0; }
.row-body .field-key { font-weight: 700; }
.row-body .field-val { display: block; margin-top: 0.6mm; }

.section-head { font-weight: 700; letter-spacing: 0.16em; margin: 1mm 0 2.5mm 0; }
.subsec-head { font-weight: 700; margin: 3mm 0 1mm 0; letter-spacing: 0.04em; }
.subsec-head:first-child { margin-top: 0; }

.muted { color: var(--navy-soft); }
.note { font-style: italic; }

.kv { display: grid; grid-template-columns: 56mm 1fr; gap: 1.5mm 8mm; margin: 0.5mm 0; }
.kv .k { font-weight: 700; }

.scope-list { list-style: none; padding-left: 0; counter-reset: scope; }
.scope-list li {
  counter-increment: scope; padding-left: 7mm; position: relative; margin: 1mm 0;
}
.scope-list li::before {
  content: counter(scope) "."; position: absolute; left: 0; font-weight: 700;
}

.optional-block { margin-top: 2.5mm; }
.optional-block .opt-name  { font-weight: 700; margin-bottom: 0.8mm; }
.optional-block .opt-price { font-weight: 700; margin-bottom: 0.6mm; }

.commercial-table {
  width: 100%; border-collapse: collapse; margin-top: 2mm;
  font-variant-numeric: tabular-nums;
}
.commercial-table thead th {
  text-align: left; font-weight: 700;
  padding: 1.6mm 0 1.4mm 0;
  border-bottom: 1.1px solid var(--rule);
  letter-spacing: 0.04em;
}
.commercial-table thead th.col-price { text-align: right; width: 32mm; }
.commercial-table tbody td {
  padding: 1.6mm 0;
  border-bottom: 0.6px dashed var(--rule);
  vertical-align: top;
}
.commercial-table tbody td.col-price { text-align: right; white-space: nowrap; }
.commercial-table tbody tr.total td {
  border-top: 1.2px solid var(--rule);
  border-bottom: 1.2px solid var(--rule);
  font-weight: 700; padding-top: 2.2mm; padding-bottom: 2.2mm;
}
.commercial-foot { margin-top: 4mm; }
.commercial-foot .field { margin-bottom: 2.4mm; }

/* ---------- Generic data tables (e.g. per-product pricing tiers) ---------- */
.data-table-title { font-weight: 700; letter-spacing: 0.04em; margin: 3mm 0 1.2mm 0; }
.data-table {
  width: 100%; border-collapse: collapse; margin: 0 0 2.5mm 0;
  font-variant-numeric: tabular-nums;
}
.data-table th, .data-table td {
  border: 0.8px solid var(--rule);
  padding: 1.3mm 2.2mm; text-align: left; vertical-align: top;
}
.data-table th { font-weight: 700; letter-spacing: 0.03em; }
.data-table th:last-child, .data-table td.col-price, .data-table td:last-child {
  text-align: right; white-space: nowrap;
}
.data-table tr.total td { font-weight: 700; background: rgba(28, 44, 64, 0.09); }
.data-table tr.total td:first-child { text-align: center; }
"""


# --------------------------------------------------------------------------
# Spanish default clause text (overridable via config)
# --------------------------------------------------------------------------

DEFAULT_CHANGE_REQUEST = {
    "intro": "Cualquier modificación de alcance después de aprobación puede:",
    "bullets": [
        "afectar tiempos de entrega",
        "generar costos adicionales",
        "requerir actualización contractual",
    ],
    "approval": "Todas las modificaciones relevantes deberán aprobarse por escrito.",
}

DEFAULT_LIABILITY = {
    "intro": "Nuntui desarrolla sistemas asistidos por inteligencia artificial diseñados para apoyar operaciones, experiencia digital y organización comercial.",
    "responsibility_intro": "El cliente mantiene responsabilidad sobre:",
    "client_responsible": [
        "decisiones operativas",
        "cumplimiento legal",
        "aprobaciones finales",
        "supervisión humana",
    ],
    "no_guarantee": "Nuntui no garantiza resultados financieros específicos, incremento de ventas ni métricas comerciales exactas.",
}

DEFAULT_CONFIDENTIALITY = {
    "intro": "Ambas partes acuerdan mantener confidencialidad respecto a:",
    "items": [
        "información comercial",
        "datasets",
        "workflows",
        "procesos internos",
        "información estratégica",
    ],
    "closing": "Salvo acuerdo contrario por escrito.",
}

DEFAULT_PROJECT_TIMELINE = {
    "paragraphs": [
        "Para mantener el ritmo de proyecto acordado, el cliente se compromete a aportar feedback, aprobaciones o aclaraciones solicitadas dentro de las 24 horas siguientes a recibir un entregable, versión de prueba, pregunta o solicitud de revisión por parte de Nuntui.",
        "Si el feedback no se proporciona dentro de este plazo, la planificación del proyecto podrá ajustarse en consecuencia. Si el retraso supera los 3 días hábiles, Nuntui podrá pausar el proyecto y reagendar el trabajo restante en la siguiente ventana de entrega disponible.",
        "Cualquier coordinación adicional, pruebas repetidas o retrabajo causados por retrasos en el feedback podrán requerir una actualización de la planificación y honorarios adicionales si procede.",
    ],
}


# --------------------------------------------------------------------------
# Section labels — Spanish defaults, overridable via config.labels
# --------------------------------------------------------------------------

DEFAULT_LABELS = {
    "cover_title":            "PROPUESTA",
    "runhead_left":           "NUNTUI",
    "runhead_right":          "PROPUESTA",
    "section_client_info":    "INFORMACIÓN DEL CLIENTE",
    "section_project_overview": "OVERVIEW DEL PROYECTO",
    "kv_company_name":        "Cliente / Empresa:",
    "kv_primary_contact":     "Contacto Principal:",
    "kv_email":               "Email:",
    "kv_phone":               "Teléfono:",
    "kv_address":             "Dirección:",
    "kv_country":             "País:",
    "kv_project_name":        "Nombre del Proyecto:",
    "kv_project_type":        "Tipo de Proyecto:",
    "kv_project_scope":       "Alcance del Proyecto:",
    "kv_operational_goal":    "Objetivo Operativo:",
    "kv_primary_channels":    "Canales Principales:",
    "kv_target_audience":     "Audiencia Objetivo:",
    "setup_label":            "Set-Up — Arquitectura<br/>Inicial",
    "setup_includes":         "INCLUYE:",
    "setup_optional":         "COMPONENTES OPCIONALES:",
    "setup_result":           "Resultado:",
    "avatar_visual_label":    "Avatar y Producción<br/>Visual",
    "images_production_label": "Producción de<br/>Imágenes",
    "av_avatar_creation":     "Creación de Avatar:",
    "av_quantity":            "Cantidad:",
    "av_style":               "Estilo de Avatar:",
    "av_video_type":          "Tipo de Video:",
    "av_number_of_videos":    "Cantidad de Videos:",
    "av_duration":            "Duración:",
    "av_price":               "Precio:",
    "av_deliverables":        "Entregables:",
    "av_video_deliverables":  "Entregables de Video:",
    "not_applicable":         "No aplica a este proyecto.",
    "preconditions_label":    "Precondiciones<br/>del Proyecto",
    "deliverables_label":     "Entregables<br/>del Cliente",
    "ip_label":               "Propiedad<br/>Intelectual",
    "maintenance_label":      "Operaciones &amp; Mantenimiento",
    "timeline_label":         "Cronograma",
    "payment_label":          "Términos de Pago",
    "commercial_label":       "Resumen<br/>Comercial",
    "change_request_label":   "Solicitud<br/>de Cambios",
    "project_timeline_label": "Planificación<br/>del Proyecto",
    "liability_label":        "Limitación de<br/>Responsabilidad",
    "confidentiality_label":  "Confidencialidad",
    "disclaimer_label":       "Disclaimer",
    "feedback_window":        "El cliente debe entregar feedback dentro de:",
    "revision_rounds":        "Rondas de revisión incluidas:",
    "additional_revisions":   "Revisiones adicionales:",
    "dependencies_label":     "Dependencias requeridas del cliente:",
    "client_provides_label":  "El cliente se compromete a proveer:",
    "client_ownership":       "Propiedad del Cliente:",
    "nuntui_ownership":       "Propiedad de Nuntui:",
    "nuntui_ownership_intro": "Nuntui retiene la propiedad de:",
    "third_party_tools":      "Herramientas de Terceros:",
    "client_acknowledgements": "El cliente reconoce que:",
    "maintenance_plan":       "Plan de Mantenimiento:",
    "maintenance_cost":       "Costo de Mantenimiento:",
    "maintenance_includes":   "Incluye:",
    "retainer":               "Retainer:",
    "per_incident":           "Por incidente:",
    "start_date":             "Fecha de Inicio:",
    "estimated_delivery":     "Fecha Estimada de Entrega:",
    "delivery_conditions":    "Condiciones de Entrega:",
    "delivery_within":        "El producto final será entregado en:",
    "starting_after":         "Iniciando después de:",
    "total_value":            "Valor Total del Proyecto:",
    "deposit_required":       "Depósito Requerido:",
    "deposit_due":            "Fecha de Pago del Depósito:",
    "remaining_balance":      "Saldo Restante:",
    "final_condition":        "Condición de Pago Final:",
    "vat":                    "IVA:",
    "payment_method":         "Método de Pago:",
    "phase_deliverable":      "Fase / Entregable",
    "price":                  "Precio",
    "total":                  "TOTAL",
    "to_start":               "PARA INICIAR:",
    "pricing_valid":          "Precios válidos:",
    "excluded":               "Excluido:",
    "responsibility_intro":   "El cliente mantiene responsabilidad sobre:",
}


def get_label(cfg: dict, key: str) -> str:
    overrides = cfg.get("labels", {}) or {}
    return overrides.get(key, DEFAULT_LABELS.get(key, key))


# --------------------------------------------------------------------------
# Page primitives
# --------------------------------------------------------------------------

def page_running(num: int, body: str, cfg: dict, key: str = "") -> str:
    left  = esc(get_label(cfg, "runhead_left"))
    right = esc(get_label(cfg, "runhead_right"))
    attr  = f' data-section-key="{esc(key)}"' if key else ""
    return f"""
<section class="page"{attr}>
  <div class="runhead">
    <span class="l">{left}</span>
    <span class="r">{right}</span>
  </div>
  {body}
  <div class="pagenum">- {num} -</div>
</section>
"""


def row(label_html: str, qualifier_lines: list[str], body_html: str) -> str:
    quals = "".join(f'<span class="qual">{esc(q)}</span>' for q in qualifier_lines)
    return f"""
  <div class="row">
    <div class="row-label">{label_html}{quals}</div>
    <div class="row-body">{body_html}</div>
  </div>"""


def na_body(label: str, cfg: dict) -> str:
    na = esc(get_label(cfg, "not_applicable"))
    return f"<p><strong>{na}</strong></p><p>{esc(label)} no está incluido en el alcance de esta propuesta.</p>"


# --------------------------------------------------------------------------
# Cover
# --------------------------------------------------------------------------

def page_cover(cfg: dict, logo_b64: str) -> str:
    cover = cfg.get("cover", {})
    brand        = esc(cover.get("brand", get_label(cfg, "runhead_left")))
    client_label = esc(cover.get("client_label", ""))
    project_name = cover.get("project_name", "")
    title        = cover.get("title", get_label(cfg, "cover_title"))

    lines = project_name.split("<br/>")
    rendered_lines = []
    for line in lines:
        words = esc(line).split()
        words_html = "&nbsp;&nbsp;&nbsp;".join(" ".join(w) for w in words)
        rendered_lines.append(words_html)
    project_html = "<br/>".join(rendered_lines)

    return f"""
<section class="page cover" data-section-key="cover">
  <div class="runhead">
    <span class="l">{brand}</span>
    <span class="r">{client_label}</span>
  </div>
  <div class="cover-title">{letter_spaced(title)}</div>
  <img class="cover-logo" src="data:image/png;base64,{logo_b64}" alt="Nuntui" />
  <div class="cover-project">(&nbsp;{project_html}&nbsp;)</div>
</section>
"""


# --------------------------------------------------------------------------
# Content pages — each returns the body (without page wrapper)
# --------------------------------------------------------------------------

def render_client_overview(cfg: dict) -> str:
    c = cfg.get("client", {})
    p = cfg.get("project", {})
    channels = p.get("primary_channels", "")
    if isinstance(channels, list):
        channels_html = bullets(channels)
    else:
        channels_html = rich(channels)
    return f"""
<div class="frame">
  <div class="section-head">{letter_spaced(get_label(cfg, "section_client_info"))}</div>
  {kv_grid([
    (get_label(cfg, "kv_company_name"),    c.get("company_name", "")),
    (get_label(cfg, "kv_primary_contact"), c.get("primary_contact", "")),
    (get_label(cfg, "kv_email"),           c.get("email", "")),
    (get_label(cfg, "kv_phone"),           c.get("phone", "")),
    (get_label(cfg, "kv_address"),         c.get("address", "")),
    (get_label(cfg, "kv_country"),         c.get("country", "")),
  ])}
  <div class="section-head" style="margin-top:9mm;">{letter_spaced(get_label(cfg, "section_project_overview"))}</div>
  <div class="kv">
    <span class="k">{esc(get_label(cfg, "kv_project_name"))}</span><span class="v">{rich(p.get("name", ""))}</span>
    <span class="k">{esc(get_label(cfg, "kv_project_type"))}</span><span class="v">{rich(p.get("type", ""))}</span>
    <span class="k">{esc(get_label(cfg, "kv_project_scope"))}</span><span class="v">{rich(p.get("scope", ""))}</span>
    <span class="k">{esc(get_label(cfg, "kv_operational_goal"))}</span><span class="v">{rich(p.get("operational_goal", ""))}</span>
    <span class="k">{esc(get_label(cfg, "kv_primary_channels"))}</span><span class="v">{channels_html}</span>
    <span class="k">{esc(get_label(cfg, "kv_target_audience"))}</span><span class="v">{rich(p.get("target_audience", ""))}</span>
  </div>
</div>
"""


def render_setup(cfg: dict) -> str:
    s = cfg.get("setup", {})
    qual_lines: list[str] = []
    if s.get("amount"):         qual_lines.append(f"({s['amount']})")
    if s.get("payment_terms"):  qual_lines.append(f"({s['payment_terms']})")

    optional_html = ""
    for opt in s.get("optional_components", []):
        if isinstance(opt, str):
            optional_html += f'<div class="optional-block"><div class="opt-name">{rich(opt)}</div></div>'
            continue
        items_html = numbered(opt.get("items", []))
        name = opt.get("name", "")
        price = opt.get("price", "")
        optional_html += f"""
<div class="optional-block">
  <div class="opt-name">{rich(name)}</div>
  {f'<div class="opt-price">{rich(price)}</div>' if price else ''}
  {items_html}
</div>
"""

    body_inner = ""
    if s.get("includes_scope"):
        body_inner += f'<div class="subsec-head">{esc(get_label(cfg, "setup_includes"))}</div>' + numbered(s["includes_scope"])
    if optional_html:
        body_inner += f'<div class="subsec-head">{esc(get_label(cfg, "setup_optional"))}</div>' + optional_html
    for tb in (s.get("tables") or []):
        body_inner += table_html(tb)
    if s.get("note"):
        body_inner += f'<p class="note muted">{rich(s["note"])}</p>'
    if s.get("result"):
        body_inner += f'<div class="subsec-head">{esc(get_label(cfg, "setup_result"))}</div>'
        body_inner += f'<p>{rich(s["result"])}</p>'

    label = s.get("label", get_label(cfg, "setup_label"))
    return f'<div class="frame">{row(label, qual_lines, body_inner)}</div>'


def render_block_visual(cfg_block: Any, fallback_label: str, cfg: dict) -> str:
    if cfg_block is None or cfg_block is False:
        return na_body(fallback_label, cfg)
    if isinstance(cfg_block, dict) and cfg_block.get("not_applicable"):
        return na_body(fallback_label, cfg)
    parts: list[str] = []
    if cfg_block.get("intro"):       parts.append(f"<p>{rich(cfg_block['intro'])}</p>")
    label_keys = [
        ("avatar_creation",   "av_avatar_creation"),
        ("quantity",          "av_quantity"),
        ("style",             "av_style"),
        ("video_type",        "av_video_type"),
        ("number_of_videos",  "av_number_of_videos"),
        ("duration",          "av_duration"),
        ("price",             "av_price"),
    ]
    for k, label_key in label_keys:
        if cfg_block.get(k):
            parts.append(field(get_label(cfg, label_key), cfg_block[k]))
    if cfg_block.get("deliverables"):
        parts.append(f"<p><strong>{esc(get_label(cfg, 'av_deliverables'))}</strong></p>" + bullets(cfg_block["deliverables"]))
    if cfg_block.get("video_deliverables"):
        parts.append(f"<p><strong>{esc(get_label(cfg, 'av_video_deliverables'))}</strong></p>" + bullets(cfg_block["video_deliverables"]))
    for tb in (cfg_block.get("tables") or []):
        parts.append(table_html(tb))
    if cfg_block.get("note"):
        parts.append(f'<p class="note muted">{rich(cfg_block["note"])}</p>')
    return "\n".join(parts)


def render_avatar_visual(cfg: dict) -> str:
    av  = cfg.get("avatar_visual", None)
    img = cfg.get("images_production", None)

    # Row label can be set inline on the block (av.label / img.label) so a
    # repurposed product carries its own title; otherwise fall back to the
    # labels-map override. Strip <br/> for the N/A fallback prose sentence.
    av_label  = (av.get("label") if isinstance(av, dict) and av.get("label")
                 else get_label(cfg, "avatar_visual_label"))
    img_label = (img.get("label") if isinstance(img, dict) and img.get("label")
                 else get_label(cfg, "images_production_label"))
    av_label_text  = av_label.replace("<br/>", " ")
    img_label_text = img_label.replace("<br/>", " ")

    av_qual = []
    if av is not None:
        if av.get("amount_currency"): av_qual.append(f"({av['amount_currency']})")
        if av.get("billing"):         av_qual.append(f"({av['billing']})")

    img_qual = []
    if img is not None:
        if img.get("amount_currency"): img_qual.append(f"({img['amount_currency']})")
        if img.get("billing"):         img_qual.append(f"({img['billing']})")

    parts = []
    parts.append(row(av_label, av_qual,
                     render_block_visual(av, av_label_text, cfg)))
    # Only show Images Production row if explicitly configured or explicitly N/A
    if img is not None or cfg.get("show_images_production_na", True):
        parts.append(row(img_label, img_qual,
                         render_block_visual(img, img_label_text, cfg)))

    return f'<div class="frame">{"".join(parts)}</div>'


def render_preconditions_deliverables(cfg: dict) -> str:
    pre = cfg.get("preconditions", {})
    d   = cfg.get("client_deliverables", {})

    pre_body = ""
    if pre.get("feedback_window"):
        pre_body += field(get_label(cfg, "feedback_window"), pre["feedback_window"])
    if pre.get("revision_rounds"):
        pre_body += field(get_label(cfg, "revision_rounds"), pre["revision_rounds"])
    if pre.get("additional_revisions"):
        pre_body += field(get_label(cfg, "additional_revisions"), pre["additional_revisions"])
    if pre.get("dependencies"):
        pre_body += f'<div class="field"><span class="field-key">{esc(get_label(cfg, "dependencies_label"))}</span></div>'
        pre_body += bullets(pre["dependencies"])

    deliv_body = ""
    if d.get("ownership_note"):    deliv_body += f"<p>{rich(d['ownership_note'])}</p>"
    if d.get("maintenance_note"):  deliv_body += f"<p>{rich(d['maintenance_note'])}</p>"
    if d.get("client_provides"):
        deliv_body += f'<p><strong>{esc(get_label(cfg, "client_provides_label"))}</strong></p>' + bullets(d["client_provides"])

    return f"""<div class="frame">
{row(get_label(cfg, "preconditions_label"), [], pre_body)}
{row(get_label(cfg, "deliverables_label"),  [], deliv_body)}
</div>"""


def render_ip(cfg: dict) -> str:
    ip = cfg.get("intellectual_property", {})
    body = ""
    if ip.get("client_ownership"):
        body += f"<p><strong>{esc(get_label(cfg, 'client_ownership'))}</strong></p>"
        body += f"<p>{rich(ip['client_ownership'])}</p>"
    if ip.get("nuntui_ownership"):
        body += f"<p><strong>{esc(get_label(cfg, 'nuntui_ownership'))}</strong></p>"
        body += f"<p>{esc(get_label(cfg, 'nuntui_ownership_intro'))}</p>"
        body += bullets(ip["nuntui_ownership"])
    if ip.get("third_party_tools"):
        body += f"<p><strong>{esc(get_label(cfg, 'third_party_tools'))}</strong></p>"
        body += f"<p>{rich(ip['third_party_tools'])}</p>"
    if ip.get("client_acknowledgements"):
        body += f"<p>{esc(get_label(cfg, 'client_acknowledgements'))}</p>" + bullets(ip["client_acknowledgements"])
    return f'<div class="frame">{row(get_label(cfg, "ip_label"), [], body)}</div>'


def render_maintenance_section(cfg: dict) -> str:
    m = cfg.get("maintenance", {})
    body = ""
    if m.get("intro"):  body += f"<p>{rich(m['intro'])}</p>"
    if m.get("plan"):   body += field(get_label(cfg, "maintenance_plan"), m["plan"])
    if m.get("cost"):
        cost = m["cost"]
        if isinstance(cost, dict):
            cost_html = ""
            if cost.get("retainer"):
                cost_html += f"<strong>{esc(get_label(cfg, 'retainer'))}</strong> {rich(cost['retainer'])}<br/>"
            if cost.get("per_incident"):
                cost_html += f"<strong>{esc(get_label(cfg, 'per_incident'))}</strong> {rich(cost['per_incident'])}"
            body += field(get_label(cfg, "maintenance_cost"), cost_html)
        else:
            body += field(get_label(cfg, "maintenance_cost"), cost)
    if m.get("includes"):
        body += f'<p><strong>{esc(get_label(cfg, "maintenance_includes"))}</strong></p>' + bullets(m["includes"])
    if m.get("note"):
        body += f'<p class="note muted">{rich(m["note"])}</p>'
    return body


def render_ip_maintenance(cfg: dict) -> str:
    return f"""<div class="frame">
{row(get_label(cfg, "ip_label"), [], _ip_body(cfg))}
{row(get_label(cfg, "maintenance_label"), [], render_maintenance_section(cfg))}
</div>"""


def _ip_body(cfg: dict) -> str:
    """IP body without the surrounding .frame — used in combined pages."""
    ip = cfg.get("intellectual_property", {})
    body = ""
    if ip.get("client_ownership"):
        body += f"<p><strong>{esc(get_label(cfg, 'client_ownership'))}</strong></p>"
        body += f"<p>{rich(ip['client_ownership'])}</p>"
    if ip.get("nuntui_ownership"):
        body += f"<p><strong>{esc(get_label(cfg, 'nuntui_ownership'))}</strong></p>"
        body += f"<p>{esc(get_label(cfg, 'nuntui_ownership_intro'))}</p>"
        body += bullets(ip["nuntui_ownership"])
    if ip.get("third_party_tools"):
        body += f"<p><strong>{esc(get_label(cfg, 'third_party_tools'))}</strong></p>"
        body += f"<p>{rich(ip['third_party_tools'])}</p>"
    if ip.get("client_acknowledgements"):
        body += f"<p>{esc(get_label(cfg, 'client_acknowledgements'))}</p>" + bullets(ip["client_acknowledgements"])
    return body


def render_maintenance(cfg: dict) -> str:
    return f'<div class="frame">{row(get_label(cfg, "maintenance_label"), [], render_maintenance_section(cfg))}</div>'


def render_timeline_section(cfg: dict) -> str:
    t = cfg.get("timeline", {})
    body = ""
    if t.get("start_date"):         body += field(get_label(cfg, "start_date"), t["start_date"])
    if t.get("estimated_delivery"): body += field(get_label(cfg, "estimated_delivery"), t["estimated_delivery"])
    if t.get("delivery_days"):
        body += f'<div class="field"><span class="field-key">{esc(get_label(cfg, "delivery_conditions"))}</span></div>'
        body += f'<p>{esc(get_label(cfg, "delivery_within"))} <strong>{esc(t["delivery_days"])}</strong></p>'
    if t.get("trigger_condition"):  body += field(get_label(cfg, "starting_after"), t["trigger_condition"])
    if t.get("note"):               body += f'<p class="note muted">{rich(t["note"])}</p>'
    return body


def render_payment_section(cfg: dict) -> str:
    p = cfg.get("payment", {})
    body = ""
    if p.get("total"):           body += field(get_label(cfg, "total_value"), p["total"])
    if p.get("deposit"):         body += field(get_label(cfg, "deposit_required"), p["deposit"])
    if p.get("deposit_due"):     body += field(get_label(cfg, "deposit_due"), p["deposit_due"])
    if p.get("remaining"):       body += field(get_label(cfg, "remaining_balance"), p["remaining"])
    if p.get("final_condition"): body += field(get_label(cfg, "final_condition"), p["final_condition"])
    if p.get("vat"):             body += field(get_label(cfg, "vat"), p["vat"])
    if p.get("method"):          body += field(get_label(cfg, "payment_method"), p["method"])
    return body


def render_timeline_payment(cfg: dict) -> str:
    return f"""<div class="frame">
{row(get_label(cfg, "timeline_label"), [], render_timeline_section(cfg))}
{row(get_label(cfg, "payment_label"),  [], render_payment_section(cfg))}
</div>"""


def render_timeline(cfg: dict) -> str:
    return f'<div class="frame">{row(get_label(cfg, "timeline_label"), [], render_timeline_section(cfg))}</div>'


def render_payment(cfg: dict) -> str:
    return f'<div class="frame">{row(get_label(cfg, "payment_label"), [], render_payment_section(cfg))}</div>'


def render_maintenance_payment(cfg: dict) -> str:
    return f"""<div class="frame">
{row(get_label(cfg, "maintenance_label"), [], render_maintenance_section(cfg))}
{row(get_label(cfg, "payment_label"),     [], render_payment_section(cfg))}
</div>"""


def _commercial_body(cfg: dict) -> str:
    c = cfg.get("commercial", {})
    rows_html = ""
    for line in c.get("lines", []):
        rows_html += f"""
    <tr>
      <td>{rich(line.get("label", ""))}</td>
      <td class="col-price">{rich(line.get("price", ""))}</td>
    </tr>"""
    if c.get("total"):
        rows_html += f"""
    <tr class="total">
      <td>{esc(get_label(cfg, "total"))}</td>
      <td class="col-price">{rich(c["total"])}</td>
    </tr>"""

    foot = ""
    for key, label_key in [
        ("to_start", "to_start"),
        ("vat",      "vat"),
        ("validity", "pricing_valid"),
        ("excluded", "excluded"),
    ]:
        if c.get(key):
            foot += field(get_label(cfg, label_key), c[key])

    return f"""
<table class="commercial-table">
  <thead>
    <tr>
      <th>{esc(get_label(cfg, "phase_deliverable"))}</th>
      <th class="col-price">{esc(get_label(cfg, "price"))}</th>
    </tr>
  </thead>
  <tbody>{rows_html}
  </tbody>
</table>
<div class="commercial-foot">{foot}</div>
"""


def render_commercial(cfg: dict) -> str:
    return f'<div class="frame">{row(get_label(cfg, "commercial_label"), [], _commercial_body(cfg))}</div>'


def render_maintenance_payment_commercial(cfg: dict) -> str:
    return f"""<div class="frame">
{row(get_label(cfg, "maintenance_label"), [], render_maintenance_section(cfg))}
{row(get_label(cfg, "payment_label"),     [], render_payment_section(cfg))}
{row(get_label(cfg, "commercial_label"),  [], _commercial_body(cfg))}
</div>"""


def render_disclaimer(cfg: dict) -> str:
    """Free-text legal/disclaimer page: optional bold heading + paragraphs.

    Config:
      "disclaimer": {
        "label": "Disclaimer",                 # left-column row label (optional)
        "heading": "DISCLAIMER SOBRE ...",      # bold section-head (optional)
        "intro": "...",                          # leading paragraph (optional)
        "paragraphs": ["...", "..."],            # body paragraphs
        "note": "..."                            # italic muted closing (optional)
      }
    """
    d = cfg.get("disclaimer", {})
    label = d.get("label", get_label(cfg, "disclaimer_label"))
    body = ""
    if d.get("heading"):
        body += f'<div class="subsec-head">{rich(d["heading"])}</div>'
    if d.get("intro"):
        body += f"<p>{rich(d['intro'])}</p>"
    for para in d.get("paragraphs", []):
        body += f"<p>{rich(para)}</p>"
    if d.get("note"):
        body += f'<p class="note muted">{rich(d["note"])}</p>'
    return f'<div class="frame">{row(label, [], body)}</div>'


def render_clauses(cfg: dict) -> str:
    cr = {**DEFAULT_CHANGE_REQUEST,   **cfg.get("change_request", {})}
    pt = {**DEFAULT_PROJECT_TIMELINE, **cfg.get("project_timeline", {})}
    lb = {**DEFAULT_LIABILITY,        **cfg.get("liability", {})}
    cf = {**DEFAULT_CONFIDENTIALITY,  **cfg.get("confidentiality", {})}

    cr_body = f"<p>{rich(cr['intro'])}</p>{bullets(cr['bullets'])}<p>{rich(cr['approval'])}</p>"
    if cr.get("engagement_note"):
        cr_body += f'<p class="note muted">{rich(cr["engagement_note"])}</p>'

    pt_body = "".join(f"<p>{rich(p)}</p>" for p in pt.get("paragraphs", []))

    lb_body  = f"<p>{rich(lb['intro'])}</p>"
    lb_body += f"<p><strong>{esc(lb['responsibility_intro'])}</strong></p>"
    lb_body += bullets(lb["client_responsible"])
    lb_body += f"<p>{rich(lb['no_guarantee'])}</p>"
    if lb.get("note"):
        lb_body += f'<p class="note muted">{rich(lb["note"])}</p>'

    cf_body  = f"<p>{rich(cf['intro'])}</p>"
    cf_body += bullets(cf["items"])
    cf_body += f"<p>{rich(cf['closing'])}</p>"

    return f"""<div class="frame">
{row(get_label(cfg, "change_request_label"),    [], cr_body)}
{row(get_label(cfg, "project_timeline_label"),  [], pt_body)}
{row(get_label(cfg, "liability_label"),         [], lb_body)}
{row(get_label(cfg, "confidentiality_label"),   [], cf_body)}
</div>"""


# --------------------------------------------------------------------------
# Page-type registry — maps "pages" config strings to render functions
# --------------------------------------------------------------------------

PAGE_RENDERERS: dict[str, Callable[[dict], str]] = {
    "client_overview":             render_client_overview,
    "setup":                       render_setup,
    "avatar_visual":               render_avatar_visual,
    "preconditions_deliverables":  render_preconditions_deliverables,
    "ip":                          render_ip,
    "ip_maintenance":              render_ip_maintenance,
    "maintenance":                 render_maintenance,
    "timeline_payment":            render_timeline_payment,
    "timeline":                    render_timeline,
    "payment":                     render_payment,
    "maintenance_payment":         render_maintenance_payment,
    "maintenance_payment_commercial": render_maintenance_payment_commercial,
    "commercial":                  render_commercial,
    "clauses":                     render_clauses,
    "disclaimer":                  render_disclaimer,
}


DEFAULT_PAGES = [
    "client_overview",
    "setup",
    "avatar_visual",
    "preconditions_deliverables",
    "ip_maintenance",
    "timeline_payment",
    "commercial",
    "clauses",
]


# --------------------------------------------------------------------------
# Edge headless PDF render + overflow check
# --------------------------------------------------------------------------

def find_edge() -> Path | None:
    candidates = [
        Path(r"C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe"),
        Path(r"C:/Program Files/Microsoft/Edge/Application/msedge.exe"),
    ]
    return next((p for p in candidates if p.exists()), None)


def _kill_tree(pid: int) -> None:
    """Windows-safe process-tree kill. Edge headless spawns renderer children
    that survive a plain Python kill of the parent; taskkill /T walks the tree."""
    try:
        subprocess.run(
            ["taskkill", "/F", "/T", "/PID", str(pid)],
            capture_output=True, timeout=10,
        )
    except Exception:
        pass


def render_pdf(html_path: Path, pdf_path: Path) -> None:
    edge = find_edge()
    if not edge:
        print("WARN: msedge.exe not found; skipping PDF render.", file=sys.stderr)
        return

    # Per-invocation profile dir so concurrent runs don't fight over a shared
    # User Data folder, and so we always have a known location to clean.
    profile_dir = Path(tempfile.mkdtemp(prefix="nuntui-edge-"))
    cmd = [
        str(edge), "--headless=new", "--disable-gpu",
        f"--user-data-dir={profile_dir}",
        "--no-pdf-header-footer", f"--print-to-pdf={pdf_path}",
        html_path.as_uri(),
    ]
    proc: subprocess.Popen | None = None
    try:
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        try:
            _, stderr = proc.communicate(timeout=120)
        except subprocess.TimeoutExpired:
            print("WARN: Edge headless hung — killing process tree.", file=sys.stderr)
            _kill_tree(proc.pid)
            try:
                proc.communicate(timeout=5)
            except Exception:
                pass
            return
        if proc.returncode != 0:
            print(f"Edge exit {proc.returncode}", file=sys.stderr)
            if stderr:
                print("stderr:", stderr[-400:], file=sys.stderr)
    finally:
        # Belt-and-braces: if Edge somehow forked off children, sweep them.
        if proc is not None and proc.poll() is None:
            _kill_tree(proc.pid)
        shutil.rmtree(profile_dir, ignore_errors=True)


FRAME_TOP_MM    = 24
FRAME_HEIGHT_MM = 250
FRAME_BOTTOM_PT = (FRAME_TOP_MM + FRAME_HEIGHT_MM) * 72 / 25.4   # ~776.4
OVERFLOW_TOL_PT = 3.0


def check_overflow(pdf_path: Path) -> list[int]:
    try:
        import fitz
    except ImportError:
        return []
    bad: list[int] = []
    doc = fitz.open(pdf_path)
    for i, page in enumerate(doc):
        if i == 0:
            continue  # cover has no frame
        for block in page.get_text("blocks"):
            x0, y0, x1, y1, text, *_ = block
            if not text.strip():
                continue
            if y0 > FRAME_BOTTOM_PT + 10 and len(text.strip()) < 8:
                continue  # the page-number footer itself
            if y1 > FRAME_BOTTOM_PT + OVERFLOW_TOL_PT:
                bad.append(i + 1)
                break
    return bad


# --------------------------------------------------------------------------
# Build orchestrator
# --------------------------------------------------------------------------

def render_html(config: dict, *, strict_logo: bool = True) -> str:
    """Render the full HTML document for a proposal config.

    Pure function — does not touch the filesystem aside from reading the
    logo asset. Reused by the editor live preview (`strict_logo=False`
    tolerates a missing logo by emitting an empty data URI placeholder).
    """
    logo_path = Path(config.get("logo", DEFAULT_LOGO))
    if not logo_path.is_absolute():
        logo_path = SKILL_DIR / logo_path
    if logo_path.exists():
        logo_b64 = base64.b64encode(logo_path.read_bytes()).decode()
    elif strict_logo:
        print(f"ERROR: logo not found at {logo_path}", file=sys.stderr)
        sys.exit(2)
    else:
        logo_b64 = ""

    pages_list = config.get("pages", DEFAULT_PAGES)
    pages_html: list[str] = [page_cover(config, logo_b64)]
    for idx, page_type in enumerate(pages_list, start=2):
        renderer = PAGE_RENDERERS.get(page_type)
        if not renderer:
            print(f"WARN: unknown page type '{page_type}' — skipping.", file=sys.stderr)
            continue
        body = renderer(config)
        pages_html.append(page_running(idx, body, config, key=page_type))

    title = f"Nuntui — {config.get('cover', {}).get('title', 'Propuesta')} — {config.get('project', {}).get('name', '')}"
    return f"""<!doctype html>
<html lang="es">
<head>
<meta charset="utf-8" />
<title>{esc(title)}</title>
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;600;700&family=Lora:ital,wght@0,400;0,700;1,400&family=Playfair+Display:ital,wght@0,400;0,700;1,400&display=swap" rel="stylesheet">
<style>{CSS}</style>
</head>
<body>
{''.join(pages_html)}
</body>
</html>
"""


def build(config: dict, out_dir: Path, basename: str) -> tuple[Path, Path]:
    html = render_html(config, strict_logo=True)
    out_dir.mkdir(parents=True, exist_ok=True)
    html_path = out_dir / f"{basename}.html"
    pdf_path  = out_dir / f"{basename}.pdf"
    html_path.write_text(html, encoding="utf-8")
    render_pdf(html_path, pdf_path)
    return html_path, pdf_path


def resolve_project_dir(config: dict, args_out: str | None, config_path: Path, basename: str) -> Path:
    parent_str = args_out or config.get("output", {}).get("dir") or str(Path.home() / "Desktop" / "NUNTUI" / "proposals")
    parent = Path(parent_str).expanduser().resolve()
    if parent.name == basename:
        return parent
    return parent / basename


def sync_json_sidecar(config_path: Path, project_dir: Path, basename: str) -> Path:
    target = project_dir / f"{basename}.json"
    project_dir.mkdir(parents=True, exist_ok=True)
    if config_path.resolve() != target.resolve():
        shutil.copyfile(config_path, target)
    return target


def main():
    ap = argparse.ArgumentParser(description="Build a Nuntui PROPUESTA from a JSON config.")
    ap.add_argument("config", help="Path to the proposal JSON config")
    ap.add_argument("--out", default=None, help="Output directory (overrides config.output.dir)")
    args = ap.parse_args()

    config_path = Path(args.config).resolve()
    if not config_path.exists():
        print(f"ERROR: config not found: {config_path}", file=sys.stderr)
        sys.exit(1)
    config = json.loads(config_path.read_text(encoding="utf-8"))

    basename = config.get("output", {}).get("basename") or config_path.stem
    project_dir = resolve_project_dir(config, args.out, config_path, basename)
    json_path = sync_json_sidecar(config_path, project_dir, basename)

    html_path, pdf_path = build(config, project_dir, basename)
    print(f"JSON: {json_path}")
    print(f"HTML: {html_path}")
    if pdf_path.exists():
        print(f"PDF:  {pdf_path}  ({pdf_path.stat().st_size:,} bytes)")
        bad = check_overflow(pdf_path)
        if bad:
            print(
                f"WARN: page-number collision risk on page(s) {bad}. "
                f"Body text extends below the frame border — trim content for those pages.",
                file=sys.stderr,
            )
    else:
        print("PDF:  (not rendered — Edge headless unavailable)")


if __name__ == "__main__":
    main()
