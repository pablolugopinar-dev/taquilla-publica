# Taquilla Pública

Boletín semanal gratuito con las ayudas públicas y las licitaciones abiertas para el sector cultural en España.

Este repositorio hace el trabajo mecánico con dos flujos de GitHub Actions:

1. **Licitaciones cada noche** (`licitaciones.yml`, 01:30 UTC): `recoger.py --modo licitaciones` lee los feeds ATOM de la Plataforma de Contratación del Sector Público solo hasta lo ya leído la noche anterior (la Plataforma los sirve muy despacio) y guarda las licitaciones culturales con plazo vigente: CPV 921, 922, 923, 925, 7995 y 92000000, sin deportes, agencias de noticias ni juego. Si el feed principal está parado, lee el paquete ZIP del mes.
2. **Ayudas y borrador semanal** (`semanal.yml`, domingos 18:00 UTC): `recoger.py --modo ayudas` consulta la API de la BDNS (convocatorias de finalidad Cultura registradas en los últimos 7 días) y `redactar.py` genera el borrador del lunes en `borradores/AAAA-MM-DD.md` y `.html` con todo lo visto por primera vez esa semana.

`data/abiertas.json` acumula todo lo que sigue en plazo; `data/placsp_estado.json` guarda hasta dónde se leyó cada feed.

Después, una tarea programada de Claude repasa el borrador, escribe la entradilla y avisa al editor, que lo revisa y lo publica en beehiiv.

## Ejecutar a mano

```bash
python tests/test_boletin.py          # pruebas sin red
python recoger.py --modo ayudas --hoy 2026-12-14         # ayudas de la semana
python recoger.py --modo licitaciones                   # licitaciones nuevas
python redactar.py --hoy 2026-12-14   # redacta
```

Sin dependencias: solo la biblioteca estándar de Python 3.10 o posterior.

## Criterios (en `config.json`)

- **Ayudas:** solo concurrencia competitiva, con plazo no vencido, presupuesto de 3.000 € o más y sin palabras de descarte (nominativas, belenes, fachadas, postales, edificios religiosos, fiestas patronales). Se clasifican en empresas y autónomos, entidades sin ánimo de lucro y creadores según el tipo de beneficiario.
- **Licitaciones:** estado «publicada», plazo de ofertas no vencido e importe de 1.000 € o más.

## Fuentes y condiciones de reutilización

- Origen de los datos: Intervención General de la Administración del Estado (Sistema Nacional de Publicidad de Subvenciones y Ayudas Públicas). Reutilización autorizada también con fines comerciales, citando la fuente, sin desnaturalizar la información y sin sugerir que la IGAE participa o patrocina ([aviso legal](https://www.infosubvenciones.es/bdnstrans/GE/es/avisolegal)).
- Plataforma de Contratación del Sector Público: reproducción autorizada citando expresamente su origen ([aviso legal](https://contrataciondelestado.es/wps/portal/info/aviso_legal)).
- La API de la BDNS puede limitar el acceso ante usos abusivos: el script va de una en una petición con pausa.
