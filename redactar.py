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


DIAS = ["lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo"]
MENORES = {"de", "del", "la", "las", "el", "los", "y", "e", "en", "a", "al", "para", "por", "con"}


def fecha_larga(d):
    return f"{DIAS[d.weekday()]} {d.day} de {MESES[d.month - 1]} de {d.year}"


def nombre_propio(s):
    """«DIPUTACIÓN PROVINCIAL DE CORUÑA, A» -> «Diputación Provincial de A Coruña».
    Solo toca los nombres escritos en mayúsculas; el resto se deja como viene."""
    s = re.sub(r"\s+", " ", s or "").strip()
    s = re.sub(r"\(\s*([^)]*?)\s*\)", r"(\1)", s)
    letras = [c for c in s if c.isalpha()]
    if not letras or sum(c.isupper() for c in letras) / len(letras) < 0.7:
        return s
    m = re.match(r"^(.*?), (A|O|EL|LA|LOS|LAS)$", s)
    if m:  # nombres oficiales con el artículo al final
        cuerpo, art = m.groups()
        i = cuerpo.find(" DE ")
        entidad = re.match(r"^(AYUNTAMIENTO|AJUNTAMENT|CONCELLO|DIPUTACI|CABILDO|CONSELL|COMARCA|MANCOMUNIDAD|DISTRITO|JUNTA)", cuerpo)
        s = f"{cuerpo[:i]} DE §{art} {cuerpo[i + 4:]}" if (entidad and i > 0) else f"§{art} {cuerpo}"

    def palabra(w, primera):
        if w.startswith("§"):
            return w[1:].capitalize()
        if w.startswith("(") and w.endswith(")"):
            return w  # siglas entre paréntesis: (ICA)
        if not primera and w.lower() in MENORES:
            return w.lower()
        return "/".join(p[:1].upper() + p[1:].lower() for p in w.split("/"))

    return " ".join(palabra(w, k == 0) for k, w in enumerate(s.split(" ")))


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
    return nombre_propio(partes[-1]) if partes else ""


def ambito_corto(a):
    return nombre_propio(re.sub(r"\bES\d*\s*-\s*", "", a or ""))


def texto_plazo(x, hoy):
    p = (x.get("plazo") or "").strip()
    if p and sum(c.isupper() for c in p) > 0.6 * max(1, sum(c.isalpha() for c in p)):
        p = p.lower()
    if not p:
        fin = "consultar la convocatoria"
        txt = f"plazo: {fin}"
    elif re.match(r"^\d{1,2}[/.-]\d{1,2}[/.-]\d{4}", p) or re.match(r"^\d{1,2} de \w+ de \d{4}", p, re.I):
        txt = f"cierra el {p}"
    else:
        txt = f"plazo: {p[:1].lower()}{p[1:]}"
    if x.get("inicio") and x["inicio"] > hoy.isoformat():
        txt = f"se abre el {dt.date.fromisoformat(x['inicio']).strftime('%d/%m/%Y')} · {txt}"
    return txt


def agrupar(items):
    """Une convocatorias gemelas (mismo título, órgano y plazo), como las líneas de una misma resolución."""
    grupos = {}
    for x in items:
        clave = (re.sub(r"\W+", " ", x["titulo"].lower()).strip()[:160], x.get("organo"), x.get("fin"), x.get("plazo"))
        grupos.setdefault(clave, []).append(x)
    return list(grupos.values())


def numero_de(hoy):
    previos = sorted(p for p in BORR.glob("*.md") if p.stem < hoy.isoformat())
    return CONFIG.get("numero_inicial", 1) + len(previos)


def item_md(grupo, hoy):
    x = grupo[0]
    org = organo_corto(x["organo"]) if x["tipo"] == "ayuda" else nombre_propio(x["organo"] or "")
    amb = ambito_corto(x.get("ambito"))
    linea = f"**{limpiar_titulo(x['titulo'])}**  \n"
    if len(grupo) > 1 and any(g.get("importe") != x.get("importe") for g in grupo):
        importes = f"{len(grupo)} líneas: " + ", ".join(euros(g.get("importe")) for g in grupo)
    else:
        importes = euros(x.get("importe")) + (" (sin IVA)" if x["tipo"] == "licitacion" and x.get("importe") else "")
    linea += f"{org}{' · ' + amb if amb else ''} · {importes}  \n"
    if len(grupo) == 1:
        fichas = f"[Ver ficha]({x['enlace']})"
    else:
        fichas = "fichas " + ", ".join(f"[{g.get('num') or k + 1}]({g['enlace']})" for k, g in enumerate(grupo))
    linea += f"{texto_plazo(x, hoy)} · {fichas}"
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
    md = [f"# {CONFIG['nombre']} · nº {n}", f"*{CONFIG['lema']}* · {fecha_larga(hoy)}", ""]
    cifras = [f"**{len(ayudas)} ayudas nuevas** con plazo abierto o próximo"]
    if licit:
        cifras.append(f"**{len(licit)} licitaciones** de cultura y eventos")
    if pronto:
        cifras.append(f"**{len(pronto)} plazos que cierran** en dos semanas")
    md.append("Esta semana: " + (", ".join(cifras[:-1]) + " y " + cifras[-1] if len(cifras) > 1 else cifras[0]) + ".")
    md.append("")
    md.append("<!-- ENTRADILLA: 2-3 frases con lo más destacado (la escribe Claude y la revisa el editor) -->")
    md.append("")

    usadas = set()
    for seg, titulo in SECCIONES:
        seleccion = [x for x in ayudas if seg in x["segmentos"] and x["id"] not in usadas]
        if not seleccion:
            continue
        grupos = sorted(agrupar(seleccion), key=lambda g: -sum(x.get("importe") or 0 for x in g))
        md += [f"## {titulo}", ""]
        for g in grupos:
            md += [item_md(g, hoy), ""]
            usadas.update(x["id"] for x in g)

    if licit:
        md += ["## Licitaciones de cultura, espectáculos y eventos", ""]
        for g in agrupar(licit):
            md += [item_md(g, hoy), ""]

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
        f"¿Te lo han reenviado? Suscríbete gratis en {CONFIG.get('url_suscripcion', '')}.",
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
