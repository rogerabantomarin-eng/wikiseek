#!/usr/bin/env python3
"""Genera wikiseek a partir de los artículos en Markdown de `fuentes/`.

Uso normal (lo hace GitHub solo, no hace falta ejecutarlo a mano):

    python3 scripts/generar.py

Para cada `fuentes/<slug>.md`:
  - crea o actualiza `articulos/<slug>.html`
  - pone la tarjeta en la portada (`index.html`)
  - añade el enlace en el menú lateral de todas las páginas
  - actualiza `assets/search-data.js` (el buscador) y `sitemap.xml`

Formato de la fuente — solo es obligatoria la primera línea de título:

    ---
    titulo: Efectos adversos extrapiramidales y síndrome neuroléptico maligno
    categoria: Temas          # Temas | Fármacos | Nootrópicos | Referencia
    tipo: Artículo            # Artículo | Informe | Índice
    resumen: Una frase que resuma el artículo.
    menu: Extrapiramidales    # texto corto para el menú (opcional)
    fecha: 2026-12-04
    etiquetas: EPS, NMS, antipsicóticos
    ---

    Primer párrafo…

    ## Un apartado

    Texto con **negrita**, *cursiva* y [enlaces](https://ejemplo.org).

Si no hay cabecera `---`, se usa el nombre del archivo como título y la fecha
de hoy, de modo que también sirve pegar texto plano y ya.
"""
from __future__ import annotations

import datetime as dt
import html as ihtml
import json
import os
import re
import sys
import unicodedata

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FUENTES = os.path.join(BASE, "fuentes")
ARTICULOS = os.path.join(BASE, "articulos")
PLANTILLA = os.path.join(ARTICULOS, "_plantilla.html")
METADATA = os.path.join(BASE, "metadata", "articulos.json")
INDICE = os.path.join(BASE, "index.html")
SEARCH_DATA = os.path.join(BASE, "assets", "search-data.js")
SITEMAP = os.path.join(BASE, "sitemap.xml")
SITIO = "https://rogerabantomarin-eng.github.io/wikiseek"

MESES = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio",
         "agosto", "septiembre", "octubre", "noviembre", "diciembre"]

CATEGORIAS = {
    "farmacos": "Fármacos",
    "nootropicos": "Nootrópicos",
    "temas": "Temas",
    "referencia": "Referencia",
}
ALIAS = {
    "farmaco": "farmacos", "fármacos": "farmacos", "farmacos": "farmacos",
    "nootropico": "nootropicos", "nootrópicos": "nootropicos", "nootropicos": "nootropicos",
    "tema": "temas", "temas": "temas",
    "referencia": "referencia", "referencias": "referencia",
}


# --------------------------------------------------------------------------- #
# utilidades
# --------------------------------------------------------------------------- #
def slugify(texto: str) -> str:
    s = unicodedata.normalize("NFD", texto.lower())
    s = "".join(c for c in s if unicodedata.category(c) != "Mn")
    s = re.sub(r"[^a-z0-9]+", "-", s).strip("-")
    return s or "articulo"


def palabras_de(texto: str) -> int:
    return len(re.findall(r"[\wáéíóúüñÁÉÍÓÚÜÑ]+", texto))


def fecha_larga(iso: str) -> str:
    try:
        d = dt.date.fromisoformat(iso)
    except Exception:
        d = dt.date.today()
    return f"{d.day} de {MESES[d.month - 1]} de {d.year}"


def numero_es(n: int) -> str:
    return f"{n:,}".replace(",", ".")


def leer(ruta: str) -> str:
    with open(ruta, encoding="utf-8", newline="") as f:
        return f.read()


def escribir(ruta: str, texto: str) -> bool:
    """Escribe solo si cambia. Devuelve True si hubo cambios."""
    if os.path.exists(ruta) and leer(ruta) == texto:
        return False
    os.makedirs(os.path.dirname(ruta), exist_ok=True)
    with open(ruta, "w", encoding="utf-8", newline="") as f:
        f.write(texto)
    return True


# --------------------------------------------------------------------------- #
# Markdown mínimo -> HTML
# --------------------------------------------------------------------------- #
def inline(s: str) -> str:
    s = ihtml.escape(s, quote=False)
    s = re.sub(r"`([^`]+)`", r"<code>\1</code>", s)
    s = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", s)
    s = re.sub(r"(?<![\*\w])\*([^*\n]+?)\*(?!\*)", r"<em>\1</em>", s)
    s = re.sub(r"\[([^\]]+)\]\((https?://[^)\s]+)\)", r'<a href="\2">\1</a>', s)
    s = s.replace(" -- ", " — ")
    return s


def tabla_html(filas: list[str]) -> str:
    """Convierte una tabla Markdown de tipo «| a | b |» en <table class="data">."""
    def celdas(f: str) -> list[str]:
        return [c.strip() for c in f.strip().strip("|").split("|")]

    cabecera = celdas(filas[0])
    cuerpo = filas[1:]
    if cuerpo and re.match(r"^[\s:|-]+$", cuerpo[0]):
        cuerpo = cuerpo[1:]
    th = "".join(f"<th>{inline(c)}</th>" for c in cabecera)
    trs = "\n".join("<tr>" + "".join(f"<td>{inline(c)}</td>" for c in celdas(f)) + "</tr>"
                    for f in cuerpo)
    return ('<div class="tabla-wrap"><table class="data">\n'
            f'<thead><tr>{th}</tr></thead><tbody>\n{trs}\n</tbody></table></div>')


def md_a_html(cuerpo: str):
    """Devuelve (html, toc) donde toc = [(nivel, id, texto)]."""
    lineas = cuerpo.replace("\r\n", "\n").split("\n")
    salida, toc = [], []
    usados: dict[str, int] = {}
    buffer: list[str] = []
    lista: list[str] = []          # líneas de la lista en curso
    tipo_lista = ""                # "ul" u "ol"
    cita: list[str] = []

    def cerrar_parrafo():
        if buffer:
            salida.append(f"<p>{inline(' '.join(buffer))}</p>")
            buffer.clear()

    def cerrar_lista():
        nonlocal tipo_lista
        if lista:
            items = "".join(f"<li>{inline(x)}</li>" for x in lista)
            salida.append(f"<{tipo_lista}>{items}</{tipo_lista}>")
            lista.clear()
        tipo_lista = ""

    def cerrar_cita():
        if cita:
            salida.append(f"<blockquote><p>{inline(' '.join(cita))}</p></blockquote>")
            cita.clear()

    def cerrar_todo():
        cerrar_parrafo()
        cerrar_lista()
        cerrar_cita()

    def ancla(texto: str) -> str:
        base = slugify(texto)
        n = usados.get(base, 0)
        usados[base] = n + 1
        return base if n == 0 else f"{base}-{n + 1}"

    def es_tabla(t: str) -> bool:
        return t.lstrip().startswith("|") and t.count("|") >= 2

    i, total = 0, len(lineas)
    while i < total:
        s = lineas[i].rstrip()
        i += 1
        if not s.strip():
            cerrar_todo()
            continue

        if es_tabla(s):
            cerrar_todo()
            filas = [s.strip()]
            while i < total and es_tabla(lineas[i]):
                filas.append(lineas[i].strip())
                i += 1
            salida.append(tabla_html(filas))
            continue

        m = re.match(r"^(#{2,4})\s+(.*)$", s)
        if m:
            cerrar_todo()
            nivel = len(m.group(1))
            texto = m.group(2).strip()
            ident = ancla(texto)
            if nivel <= 3:
                toc.append((nivel, ident, texto))
            salida.append(f'<h{nivel} id="{ident}">{inline(texto)}</h{nivel}>')
            continue

        if re.match(r"^([-*_])\s*\1\s*\1\s*$", s) or s.strip() in ("---", "***", "___"):
            cerrar_todo()
            salida.append("<hr>")
            continue

        m = re.match(r"^\s*[-*+]\s+(.*)$", s)
        if m:
            cerrar_parrafo(); cerrar_cita()
            if tipo_lista != "ul":
                cerrar_lista()
                tipo_lista = "ul"
            lista.append(m.group(1).strip())
            continue

        m = re.match(r"^\s*\d+[.)]\s+(.*)$", s)
        if m:
            cerrar_parrafo(); cerrar_cita()
            if tipo_lista != "ol":
                cerrar_lista()
                tipo_lista = "ol"
            lista.append(m.group(1).strip())
            continue

        m = re.match(r"^>\s?(.*)$", s)
        if m:
            cerrar_parrafo(); cerrar_lista()
            cita.append(m.group(1).strip())
            continue

        cerrar_lista(); cerrar_cita()
        buffer.append(s.strip())

    cerrar_todo()
    return "\n".join(salida), toc


# --------------------------------------------------------------------------- #
# fuentes
# --------------------------------------------------------------------------- #
def leer_fuente(ruta: str) -> dict:
    texto = leer(ruta).replace("\r\n", "\n")
    meta: dict[str, str] = {}
    cuerpo = texto
    if texto.startswith("---"):
        partes = texto.split("---", 2)
        if len(partes) == 3:
            cuerpo = partes[2]
            for linea in partes[1].splitlines():
                if ":" in linea:
                    k, v = linea.split(":", 1)
                    meta[k.strip().lower()] = v.strip().strip('"').strip("'")
    slug = meta.get("slug") or os.path.splitext(os.path.basename(ruta))[0]
    titulo = meta.get("titulo") or slug.replace("-", " ").capitalize()
    cat = ALIAS.get(meta.get("categoria", "").strip().lower(), "temas")
    return {
        "slug": slugify(slug),
        "titulo": titulo,
        "menu": meta.get("menu") or titulo,
        "resumen": meta.get("resumen", ""),
        "categoria": cat,
        "tipo": meta.get("tipo", "Artículo"),
        "fecha": meta.get("fecha", dt.date.today().isoformat()),
        "etiquetas": [e.strip() for e in meta.get("etiquetas", "").split(",") if e.strip()],
        "cuerpo": cuerpo.strip("\n"),
    }


# --------------------------------------------------------------------------- #
# metadatos (el índice que alimenta menús y portada)
# --------------------------------------------------------------------------- #
CARD_RE = re.compile(
    r'<a class="card" href="articulos/([^"]+)\.html" data-cat="([^"]+)" '
    r'data-title="([^"]*)">(.*?)</a>', re.S)
NAV_LINK_RE = re.compile(
    r'<li><a[^>]*href="(?:\.\./)?articulos/([^"]+)\.html"[^>]*>([^<]+)</a></li>')


def entradas_desde_portada() -> list[dict]:
    """Siembra el índice respetando el orden actual del menú lateral."""
    indice = leer(INDICE)
    fichas = {}
    for slug, cat, _, bloque in CARD_RE.findall(indice):
        h2 = re.search(r"<h2>(.*?)</h2>", bloque, re.S)
        p = re.search(r'<p>(.*?)</p>', bloque, re.S)
        meta = re.search(r'<span class="card-meta">(.*?)</span>', bloque, re.S)
        palabras, tipo = 0, "Artículo"
        if meta:
            m = re.search(r"([\d.]+)\s*palabras", meta.group(1))
            if m:
                palabras = int(m.group(1).replace(".", ""))
            m = re.search(r"·\s*([^·]+)$", meta.group(1))
            if m:
                tipo = m.group(1).strip()
        fichas[slug] = {
            "slug": slug,
            "titulo": (h2.group(1) if h2 else slug).strip(),
            "menu": (h2.group(1) if h2 else slug).strip(),
            "resumen": (p.group(1) if p else "").strip(),
            "categoria": cat, "tipo": tipo, "fecha": "", "etiquetas": [],
            "palabras": palabras, "card": True,
        }

    entradas, vistos = [], set()
    for etiqueta, cat in (("Fármacos", "farmacos"), ("Nootrópicos", "nootropicos"),
                          ("Temas", "temas"), ("Referencia", "referencia")):
        bloque = re.search(r'<p class="nav-label">' + etiqueta + r'</p>\s*<ul>(.*?)</ul>',
                           indice, re.S)
        for slug, texto in NAV_LINK_RE.findall(bloque.group(1) if bloque else ""):
            if slug in vistos:
                continue
            vistos.add(slug)
            if slug in fichas:
                e = fichas[slug]
                e["categoria"] = cat
                e["menu"] = texto.strip()
            else:
                e = {"slug": slug, "titulo": texto.strip(), "menu": texto.strip(),
                     "resumen": "", "categoria": cat, "tipo": "Artículo",
                     "fecha": "", "etiquetas": [], "palabras": 0, "card": False}
            entradas.append(e)

    for slug, e in fichas.items():
        if slug not in vistos:
            entradas.append(e)
    return entradas


def cargar_entradas() -> list[dict]:
    if os.path.exists(METADATA):
        entradas = json.loads(leer(METADATA))
    else:
        entradas = entradas_desde_portada()
    # altas nuevas
    if os.path.isdir(FUENTES):
        for nombre in sorted(os.listdir(FUENTES)):
            if not nombre.endswith(".md") or nombre.startswith("_"):
                continue
            f = leer_fuente(os.path.join(FUENTES, nombre))
            palabras = palabras_de(f["cuerpo"])
            nueva = {
                "slug": f["slug"], "titulo": f["titulo"], "menu": f["menu"],
                "resumen": f["resumen"], "categoria": f["categoria"],
                "tipo": f["tipo"], "fecha": f["fecha"],
                "etiquetas": f["etiquetas"], "palabras": palabras, "card": True,
            }
            # si ya existe el artículo, se respeta su ficha actual
            if any(e["slug"] == f["slug"] for e in entradas):
                continue
            entradas.append(nueva)
    return entradas


# --------------------------------------------------------------------------- #
# piezas de página
# --------------------------------------------------------------------------- #
def nav_items(entradas: list[dict], cat: str, prefijo: str, activo: str | None,
              salto: str = "\n", sangria: str = "", cola: str = "") -> str:
    lineas = []
    for e in entradas:
        if e["categoria"] != cat:
            continue
        clase = ' class="active"' if e["slug"] == activo else ""
        lineas.append(f'<li><a{clase} href="{prefijo}articulos/{e["slug"]}.html">'
                      f'{ihtml.escape(e["menu"])}</a></li>')
    if not lineas:
        return ""
    if not salto:                       # bloque compacto en una sola línea
        return "".join(lineas)
    return salto + sangria + (salto + sangria).join(lineas) + (cola or salto)


def toc_html(toc) -> str:
    if not toc:
        return ""
    items = "\n".join(
        f'<li class="lvl-{n}"><a href="#{i}">{ihtml.escape(t)}</a></li>'
        for n, i, t in toc)
    return (f'    <aside class="toc"><p class="toc-title">En esta página</p><ol>\n'
            f'{items}\n</ol></aside>\n')


def tarjeta(e: dict) -> str:
    return (
        f'<a class="card" href="articulos/{e["slug"]}.html" '
        f'data-cat="{e["categoria"]}" data-title="{ihtml.escape(e["titulo"], quote=True)}">\n'
        f'  <span class="card-cat">{CATEGORIAS[e["categoria"]]}</span>\n'
        f'  <h2>{ihtml.escape(e["titulo"])}</h2>\n'
        f'  <p>{ihtml.escape(e["resumen"])}</p>\n'
        f'  <span class="card-meta">{numero_es(e["palabras"])} palabras · {e["tipo"]}</span>\n'
        f'</a>'
    )


def pagina_articulo(plantilla: str, f: dict, entradas: list[dict]) -> str:
    cuerpo_html, toc = md_a_html(f["cuerpo"])
    palabras = palabras_de(f["cuerpo"])
    minutos = max(1, round(palabras / 250))
    fecha = fecha_larga(f["fecha"])
    camp = {
        "{{TITULO}}": ihtml.escape(f["titulo"]),
        "{{DESCRIPCION}}": ihtml.escape(f["resumen"] or f["titulo"], quote=True),
        "{{KICKER}}": f'{CATEGORIAS[f["categoria"]]} · {ihtml.escape(f["tipo"])}',
        "{{LEDE}}": ihtml.escape(f["resumen"]),
        "{{META}}": (f"Actualizado el {fecha} · {numero_es(palabras)} palabras "
                     f"· {minutos} min de lectura"),
        "{{FECHA}}": fecha,
        "{{TOC}}": toc_html(toc),
        "{{PROSE}}": cuerpo_html,
        "{{GRID_CLASS}}": "" if toc else " no-toc",
        "{{NAV_FARMACOS}}": nav_items(entradas, "farmacos", "../", f["slug"]),
        "{{NAV_NOOTROPICOS}}": nav_items(entradas, "nootropicos", "../", f["slug"]),
        "{{NAV_TEMAS}}": nav_items(entradas, "temas", "../", f["slug"]),
        "{{NAV_REFERENCIA}}": nav_items(entradas, "referencia", "../", f["slug"]),
    }
    salida = plantilla
    for k, v in camp.items():
        salida = salida.replace(k, v)
    return salida


# --------------------------------------------------------------------------- #
# portada, menús, buscador y sitemap
# --------------------------------------------------------------------------- #
TEMAS_RE = re.compile(r'(<p class="nav-label">Temas</p>\s*<ul>)(.*?)(</ul>)', re.S)
FARMACOS_RE = re.compile(r'(<p class="nav-label">Fármacos</p>\s*<ul>)(.*?)(</ul>)', re.S)
NOOTRO_RE = re.compile(r'(<p class="nav-label">Nootrópicos</p>\s*<ul>)(.*?)(</ul>)', re.S)
REFERENCIA_RE = re.compile(r'(<p class="nav-label">Referencia</p>\s*<ul>)(.*?)(</ul>)', re.S)


def actualizar_menus(ruta: str, entradas: list[dict], prefijo: str) -> bool:
    if not os.path.exists(ruta):
        return False
    src = leer(ruta)
    salto = "\r\n" if "\r\n" in src else "\n"
    activo = None
    m = re.search(r'<a class="active"[^>]*href="(?:\.\./)?articulos/([^"]+)\.html"', src)
    if m:
        activo = m.group(1)
    for patron, cat in ((FARMACOS_RE, "farmacos"), (NOOTRO_RE, "nootropicos"),
                        (TEMAS_RE, "temas"), (REFERENCIA_RE, "referencia")):
        def repl(mo, cat=cat):
            m2 = re.search(r"\n([ \t]*)<li", mo.group(2))
            sangria = m2.group(1) if m2 else ""
            salto_uso = salto if "\n" in mo.group(2) else ""
            cola = ""
            if "</li>" in mo.group(2):
                cola = mo.group(2)[mo.group(2).rfind("</li>") + 5:]
            return mo.group(1) + nav_items(entradas, cat, prefijo, activo,
                                           salto_uso, sangria, cola) + mo.group(3)
        src = patron.sub(repl, src, count=1)
    return escribir(ruta, src)


def actualizar_portada(entradas: list[dict]) -> None:
    src = leer(INDICE)
    faltan = [e for e in entradas
              if e.get("card", True) and f'href="articulos/{e["slug"]}.html"' not in src]
    for e in faltan:
        src = src.replace('<div class="grid" id="results">',
                          '<div class="grid" id="results">\n' + tarjeta(e), 1)

    # estadísticas: número de artículos y palabras totales
    con_tarjeta = [e for e in entradas if e.get("card", True)]
    total = sum(e["palabras"] for e in con_tarjeta)
    src = re.sub(r"<p class=\"stats\">[^<]*</p>",
                 f'<p class="stats">{len(con_tarjeta)} artículos · {numero_es(total)} palabras '
                 f'· 2 informes · 61 referencias</p>', src, count=1)
    escribir(INDICE, src)


def texto_del_prose(pagina: str) -> str:
    """Extrae el texto del bloque <div id="prose"> respetando divs anidados."""
    marca = 'id="prose">'
    i = pagina.find(marca)
    if i < 0:
        return ""
    i += len(marca)
    profundidad, fin_div = 1, len(pagina)
    for m in re.finditer(r"<div\b|</div>", pagina[i:]):
        if m.group(0).startswith("</"):
            profundidad -= 1
            if profundidad == 0:
                fin_div = i + m.start()
                break
        else:
            profundidad += 1
    texto = re.sub(r"<[^>]+>", " ", pagina[i:fin_div])
    return re.sub(r"\s+", " ", ihtml.unescape(texto)).strip()


def texto_de_fuente(slug: str) -> str:
    ruta = os.path.join(FUENTES, slug + ".md")
    if not os.path.exists(ruta):
        return ""
    f = leer_fuente(ruta)
    texto = re.sub(r"^#{1,6}\s*", "", f["cuerpo"], flags=re.M)
    texto = re.sub(r"[*`>\[\]()#]", " ", texto)
    return re.sub(r"\s+", " ", texto).strip()


DOCUMENTOS = os.path.join(BASE, "documentos")
INVESTIGACION = os.path.join(BASE, "investigacion")


# --------------------------------------------------------------------------- #
# buscador: texto de documentos
# --------------------------------------------------------------------------- #
def texto_archivo(ruta: str) -> str:
    """Texto plano de un PDF, DOCX, EPUB, PPTX o TXT (vacío si no se puede)."""
    ext = os.path.splitext(ruta)[1].lower()
    try:
        if ext == ".txt":
            return re.sub(r"\s+", " ", leer(ruta))[:40000]
        if ext == ".pdf":
            try:
                import pymupdf
            except Exception:
                return ""
            with pymupdf.open(ruta) as d:
                return re.sub(r"\s+", " ", " ".join(p.get_text() for p in d))[:40000]
        if ext in (".docx", ".pptx", ".epub"):
            import zipfile
            with zipfile.ZipFile(ruta) as z:
                nombres = [n for n in z.namelist()
                           if (ext == ".docx" and n == "word/document.xml")
                           or (ext == ".pptx" and n.startswith("ppt/slides/slide"))
                           or (ext == ".epub" and n.endswith((".xhtml", ".html")))]
                html = " ".join(z.read(n).decode("utf-8", "ignore") for n in nombres)
            texto = re.sub(r"<[^>]+>", " ", html)
            return re.sub(r"\s+", " ", ihtml.unescape(texto))[:40000]
    except Exception:
        return ""
    return ""


def _norm(t: str) -> str:
    import unicodedata
    return re.sub(r"[^a-z0-9.]", "", unicodedata.normalize("NFD", t.lower())
                  .encode("ascii", "ignore").decode())


def tarjetas_documentos() -> dict:
    """Mapa archivo normalizado -> (título, descripción, tipo) desde documentos/index.html."""
    ruta = os.path.join(DOCUMENTOS, "index.html")
    if not os.path.exists(ruta):
        return {}
    pagina = leer(ruta)
    fichas = {}
    for m in re.finditer(r'<article class="doc-card">(.*?)</article>', pagina, re.S):
        b = m.group(1)
        h2 = re.search(r"<h2>(.*?)</h2>", b, re.S)
        kind = re.search(r'class="doc-kind">(.*?)<', b)
        desc = re.search(r'class="doc-desc">(.*?)</p>', b, re.S)
        sub = re.search(r'class="doc-sub">(.*?)</p>', b, re.S)
        archivos = re.findall(r'href="([^"]+\.(?:pdf|docx|epub|pptx|txt))"', b)
        if not h2 or not archivos:
            continue
        from urllib.parse import unquote
        titulo = re.sub(r"<[^>]+>", "", h2.group(1)).strip()
        detalle = (desc or sub)
        detalle = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", detalle.group(1))).strip() if detalle else ""
        for a in archivos:
            fichas[_norm(unquote(a))] = (titulo, detalle, (kind.group(1).strip() if kind else ""))
    return fichas


def entradas_libros() -> list[dict]:
    salida = []
    for nombre in sorted(os.listdir(os.path.join(BASE, "libros"))):
        if not nombre.endswith(".html") or nombre == "index.html" or nombre.startswith("_"):
            continue
        pagina = leer(os.path.join(BASE, "libros", nombre))
        h1 = re.search(r"<h1>(.*?)</h1>", pagina, re.S)
        sub = re.search(r'class="book-sub">(.*?)</p>', pagina, re.S)
        kicker = re.search(r'class="book-kicker">(.*?)</p>', pagina, re.S)
        cuerpo = " ".join(re.findall(r'class="book-prose">(.*?)</(?:div|p)>', pagina, re.S))
        indice = " ".join(re.findall(r'<li[^>]*>(.*?)</li>', pagina, re.S))
        texto = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", cuerpo + " " + indice)).strip()
        salida.append({
            "slug": "libro-" + nombre[:-5],
            "title": (re.sub(r"<[^>]+>", "", h1.group(1)).strip() if h1 else nombre[:-5]) +
                     (": " + re.sub(r"<[^>]+>", "", sub.group(1)).strip() if sub else ""),
            "desc": re.sub(r"<[^>]+>", "", sub.group(1)).strip() if sub else "",
            "cat": "libros", "catlabel": "Libro",
            "tags": [re.sub(r"<[^>]+>", "", kicker.group(1)).strip()] if kicker else [],
            "url": "libros/" + nombre, "kind": "Libro",
            "words": len(texto.split()), "text": texto,
        })
    return salida


def entradas_documentos() -> list[dict]:
    if not os.path.isdir(DOCUMENTOS):
        return []
    fichas = tarjetas_documentos()
    salida = []
    for nombre in sorted(os.listdir(DOCUMENTOS)):
        if not nombre.lower().endswith((".pdf", ".docx", ".epub", ".pptx", ".txt")):
            continue
        ruta = os.path.join(DOCUMENTOS, nombre)
        titulo, desc, kind = fichas.get(_norm(nombre), ("", "", ""))
        if not titulo:
            titulo = os.path.splitext(nombre)[0].replace("_", " ").replace("-", " ").strip().capitalize()
        texto = texto_archivo(ruta)
        salida.append({
            "slug": "doc-" + re.sub(r"[^a-z0-9]+", "-", _norm(nombre))[:60],
            "title": titulo, "desc": desc or titulo,
            "cat": "documentos", "catlabel": "Documento",
            "tags": [kind, os.path.splitext(nombre)[1].lstrip(".").upper()],
            "url": "documentos/" + nombre, "kind": kind or "Documento",
            "words": len(texto.split()), "text": texto,
            "_ext": os.path.splitext(nombre)[1].lower(),
        })
    # una sola ficha por obra: se prefiere pdf > docx > epub > pptx > txt
    prioridad = {".pdf": 0, ".docx": 1, ".epub": 2, ".pptx": 3, ".txt": 4}
    mejores = {}
    for e in salida:
        clave = e["title"].strip().lower()
        if clave not in mejores or prioridad.get(e["_ext"], 9) < prioridad.get(mejores[clave]["_ext"], 9):
            mejores[clave] = e
    for e in salida:
        e.pop("_ext", None)
    return [e for e in salida if mejores[e["title"].strip().lower()] is e]


def entradas_investigacion() -> list[dict]:
    base = os.path.join(INVESTIGACION, "protocolos")
    if not os.path.isdir(base):
        return []
    pagina = ""
    ruta_indice = os.path.join(INVESTIGACION, "index.html")
    if os.path.exists(ruta_indice):
        pagina = leer(ruta_indice)
    titulos = re.findall(r"<h[23][^>]*>\s*(Protocolo[^<]*?)\s*</h[23]>", pagina)
    salida = []
    for i, nombre in enumerate(sorted(os.listdir(base))):
        if not nombre.lower().endswith(".pdf"):
            continue
        texto = texto_archivo(os.path.join(base, nombre))
        titulo = titulos[i] if i < len(titulos) else os.path.splitext(nombre)[0].replace("-", " ").capitalize()
        salida.append({
            "slug": "inv-" + re.sub(r"[^a-z0-9]+", "-", nombre.lower())[:60],
            "title": re.sub(r"<[^>]+>", "", titulo).strip(),
            "desc": "Protocolo de investigación abierto, publicado antes de recoger datos.",
            "cat": "investigacion", "catlabel": "Investigación",
            "tags": ["protocolo", "EMT", "marcadores digitales"],
            "url": "investigacion/protocolos/" + nombre, "kind": "Protocolo",
            "words": len(texto.split()), "text": texto,
        })
    return salida


def actualizar_buscador(entradas: list[dict]) -> None:
    """Reconstruye TODO el índice: artículos, libros, documentos e investigación."""
    datos = []
    for e in entradas:
        if not e.get("card", True):
            continue
        texto = texto_de_fuente(e["slug"])
        if not texto:
            ruta = os.path.join(ARTICULOS, e["slug"] + ".html")
            texto = texto_del_prose(leer(ruta)) if os.path.exists(ruta) else ""
        datos.append({
            "slug": e["slug"], "title": e["titulo"], "desc": e["resumen"],
            "cat": e["categoria"], "catlabel": CATEGORIAS[e["categoria"]],
            "tags": e.get("etiquetas", []), "url": f'articulos/{e["slug"]}.html',
            "kind": e["tipo"], "words": e["palabras"], "text": texto,
        })
    datos += entradas_libros()
    datos += entradas_documentos()
    datos += entradas_investigacion()

    src = leer(SEARCH_DATA) if os.path.exists(SEARCH_DATA) else ""
    fin = "\r\n" if src.endswith("\r\n") else "\n"
    escribir(SEARCH_DATA, "window.WIKI_DATA = " +
             json.dumps(datos, ensure_ascii=False, separators=(",", ":")) + ";" + fin)
    print(f"buscador: {len(datos)} fichas indexadas")


def actualizar_sitemap(entradas: list[dict]) -> None:
    src = leer(SITEMAP)
    for e in entradas:
        url = f'{SITIO}/articulos/{e["slug"]}.html'
        if url not in src:
            src = src.replace("</urlset>", f"  <url><loc>{url}</loc></url>\n</urlset>")
    escribir(SITEMAP, src)


# --------------------------------------------------------------------------- #
def main() -> int:
    forzar = "--forzar" in sys.argv
    plantilla = leer(PLANTILLA)
    entradas = cargar_entradas()

    nuevos = 0
    for nombre in sorted(os.listdir(FUENTES)) if os.path.isdir(FUENTES) else []:
        if not nombre.endswith(".md") or nombre.startswith("_"):
            continue
        f = leer_fuente(os.path.join(FUENTES, nombre))
        ruta = os.path.join(ARTICULOS, f["slug"] + ".html")
        # Solo se genera lo que aún no tiene página: los artículos ya existentes
        # tienen su propio diseño y no se tocan (salvo con --forzar).
        if os.path.exists(ruta) and not forzar:
            continue
        html = pagina_articulo(plantilla, f, entradas)
        if escribir(ruta, html):
            nuevos += 1
            print("artículo:", f["slug"])

    escribir(METADATA, json.dumps(entradas, ensure_ascii=False, indent=2) + "\n")
    actualizar_portada(entradas)

    for raiz, dirs, archivos in os.walk(BASE):
        dirs[:] = [d for d in dirs if d not in (".git", ".github", "node_modules", "fuentes")]
        for a in archivos:
            if not a.endswith(".html") or a.startswith("_"):
                continue
            ruta = os.path.join(raiz, a)
            prefijo = "../" * (len(os.path.relpath(ruta, BASE).split(os.sep)) - 1)
            if actualizar_menus(ruta, entradas, prefijo):
                print("menú:", os.path.relpath(ruta, BASE))

    actualizar_buscador(entradas)
    actualizar_sitemap(entradas)
    print(f"listo: {len(entradas)} artículos en el índice, {nuevos} regenerados")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
