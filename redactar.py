#!/usr/bin/env python3
"""Genera el borrador del número semanal a partir de data/abiertas.json.

Salida: borradores/AAAA-MM-DD.md y borradores/AAAA-MM-DD.html
Uso:    python redactar.py [--hoy AAAA-MM-DD]
"""
import argparse
import datetime as dt
import html
import json
import re
from pathlib import Path

RAIZ = Path(__file__).resolve().parent
CONFIG = json.loads((RAIZ / "config.json").read_text(encoding="utf-8"))
DATA = RAIZ / "data"
BORR = RAIZ / "borradores"

MESES = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto",
         "septiembre", "octubre", "noviembre", "diciembre"]
SECCIONES = [
    ("empresas", "Para empresas y autónomos de la cultura"),
    ("entidades", "Para asociaciones, fundaciones y entidades sin ánimo de lucro"),
    ("creadores", "Premios y becas para creadores"),
]


def fecha_larga(d):
    return f"{d.day} de {MESES[d.month - 1]} de {d.year}"


def euros(x):
    if x is None:
        return "importe no indicado"
    return f"{x:,.0f} €".replace(",", ".")


def limpiar_titulo(t, maximo=200):
    t = re.sub(r"\s+", " ", t or "").strip()
    letras = [c for c in t if c.isalpha()]
    if letras and sum(c.isupper() for c in letras) / len(letras) > 0.7:
        t = t.capitalize()
    if len(t) > maximo:
        t = t[:maximo].rsplit(" ", 1)[0] + "…"
    return t


def organo_corto(o):
    partes = [p for p in (o or "").split(" / ") if p]
    return partes[-1].title() if partes else ""


def ambito_corto(a):
    return re.sub(r"\bES\d*\s*-\s*", "", a or "").title()


def numero_de(hoy):
    previos = sorted(p for p in BORR.glob("*.md") if p.stem < hoy.isoformat())
    return CONFIG.get("numero_inicial", 1) + len(previos)


def item_md(x, hoy):
    org = organo_corto(x["organo"]) if x["tipo"] == "ayuda" else (x["organo"] or "")
    amb = ambito_corto(x.get("ambito"))
    linea = f"**{limpiar_titulo(x['titulo'])}**  \n"
    linea += f"{org}{' · ' + amb if amb else ''} · {euros(x.get('importe'))}  \n"
    plazo = x.get("plazo") or "plazo: consultar la convocatoria"
    if x.get("inicio") and x["inicio"] > hoy.isoformat():
        plazo = f"se abre el {dt.date.fromisoformat(x['inicio']).strftime('%d/%m/%Y')} · cierra {plazo}"
    else:
        plazo = f"cierra {plazo}"
    linea += f"{plazo} · [Ver ficha]({x['enlace']})"
    return linea


def construir(hoy):
    abiertas = json.loads((DATA / "abiertas.json").read_text(encoding="utf-8"))
    inicio = (hoy - dt.timedelta(days=CONFIG["dias_ventana"])).isoformat()
    nuevas = [x for x in abiertas if inicio < x.get("vista_por_primera_vez", "") <= hoy.isoformat()]
    ayudas = [x for x in nuevas if x["tipo"] == "ayuda"]
    licit = sorted((x for x in nuevas if x["tipo"] == "licitacion"), key=lambda x: (x.get("fin") or "9999"))
    limite = (hoy + dt.timedelta(days=CONFIG["dias_cierran_pronto"])).isoformat()
    pronto = [x for x in abiertas if x.get("fin") and hoy.isoformat() <= x["fin"] <= limite and x not in nuevas]

    n = numero_de(hoy)
    md = [f"# {CONFIG['nombre']} · nº {n}", f"*{CONFIG['lema']}* · lunes {fecha_larga(hoy)}", ""]
    md.append(f"Esta semana: **{len(ayudas)} ayudas nuevas** con plazo abierto o próximo, "
              f"**{len(licit)} licitaciones** de cultura y eventos y **{len(pronto)} plazos que cierran** en dos semanas.")
    md.append("")
    md.append("<!-- ENTRADILLA: 2-3 frases con lo más destacado (la escribe Claude y la revisa Pablo) -->")
    md.append("")

    usadas = set()
    for seg, titulo in SECCIONES:
        grupo = [x for x in ayudas if seg in x["segmentos"] and x["id"] not in usadas]
        if not grupo:
            continue
        grupo.sort(key=lambda x: -(x.get("importe") or 0))
        md += [f"## {titulo}", ""]
        for x in grupo:
            md += [item_md(x, hoy), ""]
            usadas.add(x["id"])

    if licit:
        md += ["## Licitaciones de cultura, espectáculos y eventos", ""]
        for x in licit:
            md += [item_md(x, hoy), ""]

    if pronto:
        md += ["## Cierran en los próximos 14 días", ""]
        for x in sorted(pronto, key=lambda x: x["fin"]):
            fin = dt.date.fromisoformat(x["fin"]).strftime("%d/%m")
            md.append(f"- **{fin}** · {limpiar_titulo(x['titulo'], 120)} · [ficha]({x['enlace']})")
        md.append("")

    md += [
        "---",
        "**Antes de presentar nada, lee la convocatoria oficial**: aquí resumimos, y los plazos y requisitos "
        "que valen son los del boletín y la sede del organismo.",
        "",
        f"Origen de los datos: Intervención General de la Administración del Estado (Sistema Nacional de Publicidad "
        f"de Subvenciones y Ayudas Públicas) y Plataforma de Contratación del Sector Público. Datos extraídos el "
        f"{hoy.strftime('%d/%m/%Y')}. {CONFIG['nombre']} es un servicio independiente: ni la IGAE ni la Plataforma "
        f"participan en él ni lo patrocinan.",
        "",
        "¿Te lo han reenviado? Suscríbete gratis en {{ENLACE_SUSCRIPCION}}.",
    ]
    return "\n".join(md) + "\n", {"numero": n, "ayudas": len(ayudas), "licitaciones": len(licit), "cierran": len(pronto)}


def md_a_html(md):
    """Conversión mínima del Markdown que genera este script a HTML apto para correo."""
    out, en_lista = [], False
    for linea in md.splitlines():
        if linea.startswith("<!--"):
            out.append(linea)
            continue
        esc = html.escape(linea)
        esc = re.sub(r"\[([^\]]+)\]\(([^)]+)\)", r'<a href="\2" style="color:#7a2e1d">\1</a>', esc)
        esc = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", esc)
        esc = re.sub(r"(?<!\*)\*([^*]+)\*(?!\*)", r"<em>\1</em>", esc)
        if esc.startswith("- "):
            if not en_lista:
                out.append("<ul>")
                en_lista = True
            out.append(f"<li>{esc[2:]}</li>")
            continue
        if en_lista:
            out.append("</ul>")
            en_lista = False
        if esc.startswith("# "):
            out.append(f'<h1 style="font-family:Georgia,serif;color:#7a2e1d">{esc[2:]}</h1>')
        elif esc.startswith("## "):
            out.append(f'<h2 style="font-family:Georgia,serif;color:#222;border-bottom:1px solid #ddd">{esc[3:]}</h2>')
        elif esc == "---":
            out.append("<hr>")
        elif esc.strip():
            out.append("<p>" + esc.replace("  ", "<br>", 1).rstrip() + "</p>")
    if en_lista:
        out.append("</ul>")
    cuerpo = "\n".join(out).replace("&lt;br&gt;", "<br>")
    return ('<!DOCTYPE html><html lang="es"><meta charset="utf-8"><body style="max-width:640px;margin:auto;'
            'font-family:-apple-system,Segoe UI,Helvetica,Arial,sans-serif;line-height:1.5;color:#222">\n'
            + cuerpo + "\n</body></html>\n")


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--hoy")
    a = ap.parse_args(argv)
    hoy = dt.date.fromisoformat(a.hoy) if a.hoy else dt.date.today()
    BORR.mkdir(exist_ok=True)
    md, resumen = construir(hoy)
    (BORR / f"{hoy.isoformat()}.md").write_text(md, encoding="utf-8")
    (BORR / f"{hoy.isoformat()}.html").write_text(md_a_html(md), encoding="utf-8")
    print(json.dumps(resumen, ensure_ascii=False))


if __name__ == "__main__":
    main()
