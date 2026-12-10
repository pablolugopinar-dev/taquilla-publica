"""Pruebas sin red: sustituyen obtener() por respuestas guardadas de las fuentes reales."""
import datetime as dt
import io
import json
import re
import shutil
import sys
import tempfile
import urllib.parse
import zipfile
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
FIX = Path(__file__).resolve().parent / "fixtures"
sys.path.insert(0, str(RAIZ))

import recoger  # noqa: E402
import redactar  # noqa: E402

BUSQ = (FIX / "bdns_busqueda.json").read_text(encoding="utf-8")
DETS = json.loads((FIX / "bdns_detalles.json").read_text(encoding="utf-8"))
FEED = (FIX / "feed.atom").read_text(encoding="utf-8")
HOY = dt.date(2026, 12, 5)


def zip_mensual():
    """Paquete ZIP como el de la Plataforma: un .atom con una entrada de diciembre (CCMA)."""
    cccb = re.search(r"<entry><id>[^<]*/4</id>.*?</entry>", FEED, re.S).group(0)
    nueva = (cccb.replace("/4</id>", "/6</id>").replace("EXP-4", "EXP-6")
             .replace("Servei de direcció tècnica del CCCB", "Sesiones de innovación para el audiovisual")
             .replace("2026-11-30T16:00:00.000+01:00", "2026-12-04T10:00:00.000+01:00")
             .replace("<cbc:EndDate>2026-12-21</cbc:EndDate>", "<cbc:EndDate>2027-01-12</cbc:EndDate>"))
    atom = FEED[:FEED.index("<entry>")] + nueva + "</feed>"
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        z.writestr("licitacionesPerfilesContratanteCompleto3.atom", atom)
    return b.getvalue()


ZIP = zip_mensual()


def falso_obtener(url, intentos=3):
    if "convocatorias/busqueda" in url:
        return BUSQ
    if "convocatorias?" in url:
        num = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)["numConv"][0]
        if num not in DETS:
            raise RuntimeError("404")
        return json.dumps(DETS[num])
    if url.endswith(".atom"):
        return FEED
    raise AssertionError(url)


def falso_obtener_bytes(url, intentos=3, timeout=60):
    if url.endswith(".zip"):
        return ZIP
    return falso_obtener(url).encode("utf-8")


def preparar(tmp):
    recoger.obtener = falso_obtener
    recoger.obtener_bytes = falso_obtener_bytes
    recoger.CONFIG["bdns"]["pausa_segundos"] = 0
    recoger.CONFIG["placsp"]["max_paginas"] = 1
    recoger.CONFIG["placsp"]["paginas_primera_vez"] = 1
    recoger.DATA = tmp / "data"
    redactar.DATA = tmp / "data"
    redactar.BORR = tmp / "borradores"


def test_todo():
    tmp = Path(tempfile.mkdtemp())
    try:
        preparar(tmp)
        log = []
        ayudas = recoger.recoger_ayudas(HOY - dt.timedelta(days=7), HOY, HOY, log=log.append)
        nums = sorted(a["num"] for a in ayudas)
        # entra la audiovisual (pymes) y la valenciana (entidades); fuera nominativa, belenes y directa
        assert nums == ["946783", "947169"], nums
        av = next(a for a in ayudas if a["num"] == "946783")
        assert av["segmentos"] == ["empresas"] and av["plazo"] == "18/02/2027 14:00"
        assert av["enlace"].endswith("/convocatorias/946783")

        lic = recoger.recoger_licitaciones(HOY - dt.timedelta(days=7), HOY, log=log.append)
        titulos = sorted(x["titulo"] for x in lic)
        # entran teatro (92000000), CCCB (79952100) y, desde el ZIP mensual, la de la CCMA;
        # fuera deportes, vencida, adjudicada y la de importe 0
        assert titulos == ["Servei de direcció tècnica del CCCB",
                           "Servicio de gestión de un centro de creación de Teatro",
                           "Sesiones de innovación para el audiovisual"], titulos
        cccb = next(x for x in lic if "CCCB" in x["titulo"])
        assert cccb["ambito"] == "Cataluña" and cccb["plazo"] == "21/12/2026 14:00"
        assert any("parece parado" in l for l in log), log  # el feed de prueba termina el 30/11
        assert any("paquete mensual 202612" in l for l in log), log
        assert recoger.meses_entre(dt.date(2026, 11, 28), dt.date(2026, 12, 5)) == ["202611", "202612"]

        # recogida incremental: con el estado guardado, la segunda lectura se para en la primera página
        estado = {}
        recoger.recoger_licitaciones(HOY - dt.timedelta(days=7), HOY, log=log.append, estado=estado)
        assert estado["principal"] == "2026-11-30T20:07:41.554+01:00", estado
        assert len(estado["vistos"]) == 6, len(estado["vistos"])  # 6 entradas del feed de prueba
        log2 = []
        recoger.CONFIG["placsp"]["max_paginas"] = 5
        recoger.recoger_licitaciones(HOY - dt.timedelta(days=7), HOY, log=log2.append, estado=estado)
        recoger.CONFIG["placsp"]["max_paginas"] = 1
        assert any("principal: 1 páginas" in l for l in log2), log2
        assert any("0 entradas nuevas" in l for l in log2), log2

        recoger.DATA.mkdir(parents=True)
        abiertas = recoger.actualizar_abiertas(ayudas + lic, HOY)
        assert [x["id"] for x in abiertas][0] == "placsp-1"  # la que antes cierra va primero
        md, res = redactar.construir(HOY)
        assert res == {"numero": 1, "ayudas": 2, "licitaciones": 3, "cierran": 0}, res
        assert "## Para empresas y autónomos de la cultura" in md
        assert "Origen de los datos: Intervención General de la Administración del Estado" in md
        assert "se abre el 18/01/2027" in md
        html = redactar.md_a_html(md)
        assert "<h2" in html and "&lt;strong" not in html

        # una semana después: lo de la semana anterior aparece en «cierran pronto», no como nuevo
        semana2 = HOY + dt.timedelta(days=7)
        recoger.actualizar_abiertas([], semana2)
        md2, res2 = redactar.construir(semana2)
        assert res2["ayudas"] == 0 and res2["cierran"] >= 2, res2
        print("OK", res, res2)
    finally:
        shutil.rmtree(tmp)


if __name__ == "__main__":
    test_todo()
