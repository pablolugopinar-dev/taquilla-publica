#!/usr/bin/env python3
"""Recoge ayudas (BDNS/SNPSAP) y licitaciones (PLACSP) del sector cultural.

Si el feed principal de la Plataforma está parado, lee el paquete ZIP del mes, que se actualiza a diario.

Salida:
  data/<modo>-AAAA-MM-DD.json  -> lo recogido en esa ejecución
  data/abiertas.json           -> todo lo que sigue con plazo abierto (acumulado)
  data/placsp_estado.json      -> hasta dónde se leyó cada feed (recogida incremental)

Uso:  python recoger.py [--hoy AAAA-MM-DD] [--modo todo|ayudas|licitaciones]
Sin dependencias externas (solo biblioteca estándar).
"""
import argparse
import datetime as dt
import gzip
import io
import json
import re
import sys
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

RAIZ = Path(__file__).resolve().parent
CONFIG = json.loads((RAIZ / "config.json").read_text(encoding="utf-8"))
DATA = RAIZ / "data"

SEG_EMPRESAS = "empresas"      # pymes, autónomos y grandes empresas
SEG_ENTIDADES = "entidades"    # asociaciones, fundaciones y otras sin actividad económica
SEG_CREADORES = "creadores"    # personas físicas sin actividad económica (premios, becas)


# --------------------------------------------------------------------------- red
def obtener_bytes(url, intentos=3, timeout=120):
    """Descarga una URL y devuelve los bytes (pide compresión gzip). Reintenta con espera creciente."""
    cab = {"User-Agent": f"BoletinCulturaBot/0.1 (+{CONFIG.get('contacto_bot', '')})",
           "Accept": "application/json, application/atom+xml, application/zip, */*",
           "Accept-Encoding": "gzip"}
    ultimo = None
    for i in range(intentos):
        try:
            req = urllib.request.Request(url, headers=cab)
            with urllib.request.urlopen(req, timeout=timeout) as r:
                datos = r.read()
                if (r.headers.get("Content-Encoding") or "").lower() == "gzip":
                    datos = gzip.decompress(datos)
                return datos
        except Exception as e:  # noqa: BLE001
            ultimo = e
            time.sleep(5 * (i + 1))
    raise RuntimeError(f"No se pudo descargar {url}: {ultimo}")


def obtener(url, intentos=3):
    """Descarga una URL y devuelve el texto."""
    return obtener_bytes(url, intentos).decode("utf-8", errors="replace")


def ddmmaaaa(d):
    return d.strftime("%d/%m/%Y")


# --------------------------------------------------------------------------- BDNS
def bdns_busqueda(desde, hasta, finalidad=None, descripcion=None):
    cfg = CONFIG["bdns"]
    base = cfg["base"] + "convocatorias/busqueda"
    pagina, total = 0, []
    while True:
        params = {"vpd": "GE", "page": pagina, "pageSize": cfg["page_size"],
                  "fechaDesde": ddmmaaaa(desde), "fechaHasta": ddmmaaaa(hasta)}
        if finalidad:
            params["finalidad"] = finalidad
        if descripcion:
            params["descripcion"] = descripcion
            params["descripcionTipoBusqueda"] = 1
        js = json.loads(obtener(base + "?" + urllib.parse.urlencode(params)))
        total.extend(js.get("content", []))
        if js.get("last", True) or not js.get("content"):
            break
        pagina += 1
        time.sleep(cfg["pausa_segundos"])
    return total


def bdns_detalle(num):
    url = CONFIG["bdns"]["base"] + "convocatorias?" + urllib.parse.urlencode({"numConv": num, "vpd": "GE"})
    return json.loads(obtener_bytes(url, intentos=2, timeout=20).decode("utf-8", errors="replace"))


def segmentos(det):
    segs = set()
    for b in det.get("tiposBeneficiarios") or []:
        d = (b.get("descripcion") or "").upper()
        if "QUE DESARROLLAN ACTIVIDAD ECON" in d or "GRAN EMPRESA" in d or "PYME" in d:
            segs.add(SEG_EMPRESAS)
        elif "JURÍDICAS QUE NO DESARROLLAN" in d or "JURIDICAS QUE NO DESARROLLAN" in d:
            segs.add(SEG_ENTIDADES)
        elif "FÍSICAS QUE NO DESARROLLAN" in d or "FISICAS QUE NO DESARROLLAN" in d:
            segs.add(SEG_CREADORES)
    return sorted(segs)


def plazo_ayuda(det):
    """Devuelve (fecha_fin ISO o None, texto del plazo)."""
    fin = det.get("fechaFinSolicitud")
    texto = det.get("textFin") or ""
    if not texto and fin:
        texto = dt.date.fromisoformat(fin).strftime("%d/%m/%Y")
    return fin, texto.strip()


def es_util(det, hoy):
    """Concurrencia competitiva, plazo no vencido, presupuesto suficiente y sin palabras de descarte."""
    cfg = CONFIG["bdns"]
    if "competitiva" not in (det.get("tipoConvocatoria") or "").lower():
        return False
    fin, _ = plazo_ayuda(det)
    if fin and fin < hoy.isoformat():
        return False
    pres = det.get("presupuestoTotal")
    if pres is not None and pres < cfg["presupuesto_minimo"]:
        return False
    desc = (det.get("descripcion") or "").lower()
    if any(re.search(p, desc) for p in cfg["descartar_si_descripcion"]):
        return False
    return bool(segmentos(det))


def ficha_ayuda(det):
    org = det.get("organo") or {}
    fin, texto_fin = plazo_ayuda(det)
    num = str(det.get("codigoBDNS"))
    return {
        "tipo": "ayuda",
        "id": f"bdns-{num}",
        "num": num,
        "titulo": re.sub(r"\s+", " ", det.get("descripcion") or "").strip(),
        "organo": " / ".join(x for x in [org.get("nivel1"), org.get("nivel2"), org.get("nivel3")] if x),
        "administracion": org.get("nivel1"),
        "ambito": "; ".join(r.get("descripcion", "") for r in det.get("regiones") or []),
        "importe": det.get("presupuestoTotal"),
        "inicio": det.get("fechaInicioSolicitud"),
        "fin": fin,
        "plazo": texto_fin,
        "segmentos": segmentos(det),
        "beneficiarios": [b.get("descripcion") for b in det.get("tiposBeneficiarios") or []],
        "registrada": det.get("fechaRecepcion"),
        "enlace": f"https://www.infosubvenciones.es/bdnstrans/GE/es/convocatorias/{num}",
        "sede": det.get("sedeElectronica"),
        "bases": det.get("urlBasesReguladoras"),
        "fuente": "BDNS",
    }


def recoger_ayudas(desde, hasta, hoy, log=print):
    cfg = CONFIG["bdns"]
    candidatas = {}
    for f in cfg["finalidades"]:
        for c in bdns_busqueda(desde, hasta, finalidad=f):
            candidatas[str(c["numeroConvocatoria"])] = c
    for palabra in cfg.get("busquedas_extra", []):
        for c in bdns_busqueda(desde, hasta, descripcion=palabra):
            candidatas[str(c["numeroConvocatoria"])] = c
    log(f"BDNS: {len(candidatas)} convocatorias registradas entre {desde} y {hasta}")
    descarte = re.compile("|".join(cfg["descartar_si_descripcion"]), re.I)
    utiles, errores, t0 = [], 0, time.time()
    for k, (num, c) in enumerate(candidatas.items(), 1):
        if k % 50 == 0:
            log(f"  BDNS: {k}/{len(candidatas)} revisadas, {len(utiles)} útiles, {time.time() - t0:.0f} s")
        if descarte.search(c.get("descripcion") or ""):
            continue  # ahorra la llamada de detalle
        time.sleep(cfg["pausa_segundos"])
        try:
            det = bdns_detalle(num)
        except Exception as e:  # noqa: BLE001
            errores += 1
            log(f"  aviso: detalle {num} no disponible ({e})")
            continue
        if es_util(det, hoy):
            utiles.append(ficha_ayuda(det))
    log(f"BDNS: {len(utiles)} útiles (competitivas, abiertas o futuras); {errores} errores")
    return utiles


# --------------------------------------------------------------------------- PLACSP
def _hijos(el, nombre):
    return [x for x in el.iter() if x.tag.rsplit("}", 1)[-1] == nombre]


def _texto(el, nombre):
    if el is None:
        return ""
    xs = _hijos(el, nombre)
    return (xs[0].text or "").strip() if xs else ""


def _primero(el, nombre):
    xs = _hijos(el, nombre) if el is not None else []
    return xs[0] if xs else None


def parsear_feed(xml_texto):
    """Devuelve (entradas, url_siguiente). Cada entrada es un dict con los campos útiles."""
    raiz = ET.fromstring(xml_texto)
    siguiente = None
    for l in raiz:
        if l.tag.rsplit("}", 1)[-1] == "link" and l.get("rel") == "next":
            siguiente = l.get("href")
    entradas = []
    for e in raiz:
        if e.tag.rsplit("}", 1)[-1] != "entry":
            continue
        enlace = ""
        for l in e:
            if l.tag.rsplit("}", 1)[-1] == "link" and l.get("href"):
                enlace = l.get("href")
                break
        parte = _primero(e, "LocatedContractingParty")
        proy = _primero(e, "ProcurementProject")
        proc = _primero(e, "TenderingProcess")
        plazo = _primero(proc, "TenderSubmissionDeadlinePeriod")
        importe = _texto(proy, "TaxExclusiveAmount")
        entradas.append({
            "id_feed": _texto(e, "id"),
            "actualizado": _texto(e, "updated"),
            "titulo": re.sub(r"\s+", " ", _texto(e, "title")),
            "enlace": enlace,
            "estado": _texto(e, "ContractFolderStatusCode"),
            "expediente": _texto(e, "ContractFolderID"),
            "organo": _texto(_primero(parte, "PartyName"), "Name") if parte is not None else "",
            "tipo_contrato": _texto(proy, "TypeCode"),
            "importe": float(importe) if importe else None,
            "cpvs": list(dict.fromkeys(x.text.strip() for x in _hijos(proy, "ItemClassificationCode") if x.text)) if proy is not None else [],
            "lugar": _texto(proy, "CountrySubentity"),
            "nuts": _texto(proy, "CountrySubentityCode"),
            "fin_fecha": _texto(plazo, "EndDate"),
            "fin_hora": _texto(plazo, "EndTime"),
            "procedimiento": _texto(proc, "ProcedureCode"),
        })
    return entradas, siguiente


def es_cultural(ent):
    cfg = CONFIG["placsp"]
    if ent["estado"] != "PUB":
        return False
    cpvs = [c for c in ent["cpvs"] if not c.startswith(tuple(cfg.get("cpv_excluir", [])))]
    if not any(c.startswith(tuple(cfg["cpv_prefijos"])) or c in cfg.get("cpv_exactos", []) for c in cpvs):
        return False
    if ent["importe"] is not None and ent["importe"] < cfg["importe_minimo"]:
        return False
    return True


def region_por_enlace(url):
    host = urllib.parse.urlparse(url or "").netloc
    for dominio, region in CONFIG["placsp"].get("region_por_dominio", {}).items():
        if host.endswith(dominio):
            return region
    return ""


def ficha_licitacion(ent):
    fin = ent["fin_fecha"][:10] if ent["fin_fecha"] else None
    plazo = ""
    if fin:
        plazo = dt.date.fromisoformat(fin).strftime("%d/%m/%Y") + (f" {ent['fin_hora'][:5]}" if ent["fin_hora"] else "")
    return {
        "tipo": "licitacion",
        "id": "placsp-" + (ent["id_feed"].rsplit("/", 1)[-1] or ent["expediente"]),
        "titulo": ent["titulo"],
        "organo": ent["organo"],
        "ambito": ent["lugar"] or region_por_enlace(ent["enlace"]),
        "nuts": ent["nuts"],
        "importe": ent["importe"],
        "cpvs": ent["cpvs"],
        "expediente": ent["expediente"],
        "fin": fin,
        "plazo": plazo,
        "actualizado": ent["actualizado"],
        "enlace": ent["enlace"],
        "fuente": "PLACSP",
    }


def meses_entre(desde, hasta):
    """Lista de 'AAAAMM' de los meses que toca el intervalo [desde, hasta]."""
    meses, d = [], desde.replace(day=1)
    while d <= hasta:
        meses.append(d.strftime("%Y%m"))
        d = (d + dt.timedelta(days=32)).replace(day=1)
    return meses


def entradas_de_zip(url):
    """Lee un paquete ZIP de la Plataforma (ficheros .atom) y devuelve todas sus entradas."""
    datos = obtener_bytes(url, timeout=300)
    entradas = []
    with zipfile.ZipFile(io.BytesIO(datos)) as z:
        for nombre in z.namelist():
            if nombre.endswith(".atom"):
                entradas.extend(parsear_feed(z.read(nombre).decode("utf-8", errors="replace"))[0])
    return entradas


def _anotar(entradas, vistas, desde, hoy):
    """Guarda las licitaciones culturales con plazo vigente. No filtra por fecha de actualización:
    la Plataforma a veces publica con días de retraso, y lo que cuenta es que el plazo siga abierto."""
    for ent in entradas:
        if not es_cultural(ent):
            continue
        f = ficha_licitacion(ent)
        if f["fin"] and f["fin"] < hoy.isoformat():
            continue
        if f["id"] not in vistas or f["actualizado"] > vistas[f["id"]]["actualizado"]:
            vistas[f["id"]] = f


def recoger_licitaciones(desde, hoy, log=print, estado=None, al_pagina=None):
    """Lee cada feed desde la cabeza hacia atrás y se detiene en la primera página sin nada nuevo
    (entradas ya vistas en ejecuciones anteriores, guardadas en estado['vistos']).
    La primera vez lee como mucho `paginas_primera_vez` páginas por feed."""
    cfg = CONFIG["placsp"]
    vistas = {}
    estado = estado if estado is not None else {}
    vistos = set(estado.get("vistos", []))
    primera_vez = not vistos
    tope_paginas = cfg.get("paginas_primera_vez", 6) if primera_vez else cfg["max_paginas"]
    parado = (hoy - dt.timedelta(days=cfg.get("dias_parado", 4))).isoformat()
    nuevos_vistos = []
    for nombre, url in cfg["feeds"].items():
        paginas, mas_reciente, t0 = 0, None, time.time()
        while url and paginas < tope_paginas:
            try:
                entradas, url = parsear_feed(obtener(url))
            except Exception as e:  # noqa: BLE001
                log(f"  aviso: feed {nombre} interrumpido en página {paginas + 1} ({e})")
                break
            paginas += 1
            if not entradas:
                break
            claves = [f"{e['id_feed']}|{e['actualizado']}" for e in entradas]
            nuevas = [c for c in claves if c not in vistos]
            log(f"  PLACSP {nombre}: página {paginas}, de {entradas[0]['actualizado'][:16]} a "
                f"{entradas[-1]['actualizado'][:16]}, {len(nuevas)} entradas nuevas, {time.time() - t0:.0f} s")
            mas_reciente = max(mas_reciente or "", max(e["actualizado"] for e in entradas))
            antes = set(vistas)
            _anotar(entradas, vistas, desde, hoy)
            if al_pagina:  # guarda lo encontrado sin esperar al final (la descarga puede cortarse)
                al_pagina([vistas[k] for k in vistas if k not in antes])
            nuevos_vistos.extend(nuevas)
            vistos.update(nuevas)
            if not nuevas:
                break
        log(f"PLACSP {nombre}: {paginas} páginas, entrada más reciente {mas_reciente}")
        plantilla = cfg.get("zip_mensual", {}).get(nombre)
        if mas_reciente and mas_reciente[:10] < parado:
            log(f"  AVISO: el feed {nombre} parece parado (última entrada {mas_reciente[:10]})")
            if plantilla:
                for mes in meses_entre(desde, hoy):
                    zurl = plantilla.replace("{AAAAMM}", mes)
                    try:
                        ents = entradas_de_zip(zurl)
                    except Exception as e:  # noqa: BLE001
                        log(f"  aviso: no se pudo leer {zurl} ({e})")
                        continue
                    _anotar(ents, vistas, desde, hoy)
                    ultima = max((x["actualizado"] for x in ents), default="")
                    log(f"  leído el paquete mensual {mes}: {len(ents)} entradas, la más reciente {ultima[:10]}")
        if mas_reciente:
            estado[nombre] = max(estado.get(nombre, ""), mas_reciente)
    # se guardan las últimas 30.000 claves vistas, suficiente para varias semanas
    estado["vistos"] = (estado.get("vistos", []) + nuevos_vistos)[-30000:]
    log(f"PLACSP: {len(vistas)} licitaciones culturales con plazo vigente")
    return list(vistas.values())


# --------------------------------------------------------------------------- estado
def actualizar_abiertas(nuevas, hoy):
    ruta = DATA / "abiertas.json"
    previas = json.loads(ruta.read_text(encoding="utf-8")) if ruta.exists() else []
    por_id = {x["id"]: x for x in previas}
    for x in nuevas:
        x.setdefault("vista_por_primera_vez", hoy.isoformat())
        if x["id"] in por_id:
            x["vista_por_primera_vez"] = por_id[x["id"]].get("vista_por_primera_vez", hoy.isoformat())
        por_id[x["id"]] = x
    vigentes = [x for x in por_id.values() if not x.get("fin") or x["fin"] >= hoy.isoformat()]
    # sin fecha de fin y con más de 60 días en la lista: se retira (plazos tipo «15 días hábiles desde el BOP»)
    limite = (hoy - dt.timedelta(days=60)).isoformat()
    vigentes = [x for x in vigentes if x.get("fin") or x.get("vista_por_primera_vez", hoy.isoformat()) >= limite]
    vigentes.sort(key=lambda x: (x.get("fin") or "9999", x["id"]))
    ruta.write_text(json.dumps(vigentes, ensure_ascii=False, indent=1), encoding="utf-8")
    return vigentes


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--hoy", help="fecha de referencia AAAA-MM-DD (por defecto, hoy)")
    ap.add_argument("--modo", choices=["todo", "ayudas", "licitaciones"], default="todo",
                    help="ayudas: BDNS de la última semana (rápido). licitaciones: Plataforma, "
                         "incremental desde la última ejecución (lento, pensado para cada noche)")
    a = ap.parse_args(argv)
    hoy = dt.date.fromisoformat(a.hoy) if a.hoy else dt.date.today()
    desde = hoy - dt.timedelta(days=CONFIG["dias_ventana"])
    DATA.mkdir(exist_ok=True)
    ayudas, licit = [], []
    if a.modo in ("todo", "ayudas"):
        ayudas = recoger_ayudas(desde, hoy, hoy)
    if a.modo in ("todo", "licitaciones"):
        ruta_estado = DATA / "placsp_estado.json"
        estado = json.loads(ruta_estado.read_text(encoding="utf-8")) if ruta_estado.exists() else {}
        licit = recoger_licitaciones(desde, hoy, estado=estado,
                                     al_pagina=lambda nuevas: actualizar_abiertas(nuevas, hoy) if nuevas else None)
        ruta_estado.write_text(json.dumps(estado, ensure_ascii=False, indent=1), encoding="utf-8")
    registro = {
        "generado": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
        "modo": a.modo, "hoy": hoy.isoformat(), "desde": desde.isoformat(),
        "ayudas": ayudas, "licitaciones": licit,
    }
    (DATA / f"{a.modo}-{hoy.isoformat()}.json").write_text(json.dumps(registro, ensure_ascii=False, indent=1), encoding="utf-8")
    abiertas = actualizar_abiertas(ayudas + licit, hoy)
    print(f"Listo ({a.modo}): {len(ayudas)} ayudas y {len(licit)} licitaciones recogidas; {len(abiertas)} abiertas en total.")
    if not ayudas and not licit:
        print("AVISO: no se recogió nada; revisa las fuentes.", file=sys.stderr)
        return 1 if a.modo != "licitaciones" else 0
    return 0


if __name__ == "__main__":
    sys.exit(main())
