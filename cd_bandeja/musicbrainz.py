"""Identificación de discos en MusicBrainz: consulta de disc ID, extracción
de metadatos del álbum y las pistas, y descarga de portadas.

Usa solo la librería estándar (urllib). Las funciones HTTP no se prueban
contra la red en los tests unitarios; se prueban en la tarea 9 (prueba real).
"""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from datetime import datetime

# ── Dataclasses ──────────────────────────────────────────────────────────────


@dataclass
class Pista:
    """Una pista de un CD identificada en MusicBrainz.

    Atributos
    ---------
    numero:
        Número de pista (1-based).
    titulo:
        Título de la canción.
    artista:
        Artista de la pista (puede diferir del artista del álbum).
    recording_id:
        MBID del *recording* en MusicBrainz, o ``None``.
    """

    numero: int
    titulo: str
    artista: str
    recording_id: str | None


@dataclass
class Album:
    """Metadatos de un álbum obtenidos de MusicBrainz.

    Atributos
    ---------
    artista:
        Artista principal del álbum.
    titulo:
        Título del álbum.
    anio:
        Año de publicación (4 dígitos), o ``None``.
    release_id:
        MBID de la edición (*release*), o ``None``.
    artista_id:
        MBID del artista, o ``None``.
    release_group_id:
        MBID del grupo de ediciones (*release group*), o ``None``.
    medio:
        Número de disco dentro del álbum (1-based).
    medios_total:
        Número total de discos del álbum.
    pistas:
        Lista de :class:`Pista` en orden.
    """

    artista: str
    titulo: str
    anio: str | None
    release_id: str | None
    artista_id: str | None
    release_group_id: str | None
    medio: int
    medios_total: int
    pistas: list[Pista]


# ── Helpers ──────────────────────────────────────────────────────────────────


def _acreditar(artist_credit: list[dict]) -> str:
    """Concatena los nombres de un *artist-credit* de MusicBrainz.

    MusicBrainz representa los artistas como una lista de objetos con
    ``name`` y ``joinphrase``.  Esta función los une respetando las frases
    de unión (p. ej. ``"Artist A & Artist B"``).
    """
    partes: list[str] = []
    for entrada in artist_credit:
        nombre = entrada.get("name", entrada.get("artist", {}).get("name", ""))
        joinphrase = entrada.get("joinphrase", "")
        partes.append(nombre + joinphrase)
    return "".join(partes)


def _anio_desde_fecha(date_str: str | None) -> str | None:
    """Extrae los 4 primeros caracteres de una fecha ``YYYY-MM-DD``.

    >>> _anio_desde_fecha("1998-03-11")
    '1998'
    >>> _anio_desde_fecha("1997")
    '1997'
    >>> _anio_desde_fecha(None)
    None
    >>> _anio_desde_fecha("")
    None
    """
    if date_str and len(date_str) >= 4:
        return date_str[:4]
    return None


# ── API pública ──────────────────────────────────────────────────────────────


def _es_cd(medio: dict) -> bool:
    """Un medio cuenta como CD si su formato lo dice (o no tiene formato)."""
    formato = medio.get("format") or "CD"
    return "CD" in formato and "DVD" not in formato


def album_desde_discid(resp: dict, disc_id: str,
                       preferidas: frozenset[str] | set[str] = frozenset()) -> Album | None:
    """Extrae un :class:`Album` de la respuesta JSON de MusicBrainz.

    Elige la primera edición (*release*) cuyo
    ``cover-art-archive.front == true``; si ninguna tiene portada, elige la
    primera edición de la lista.

    Dentro de la edición elegida, busca el medio cuyo ``discs[].id`` coincida
    con *disc_id*.  ``medios_total`` es el número total de medios de la
    edición.

    Parameters
    ----------
    resp:
        Respuesta JSON completa del endpoint ``/ws/2/discid/{id}``.
    disc_id:
        El disc ID que se usó en la consulta.

    Returns
    -------
    Album | None
        El álbum extraído, o ``None`` si no hay ediciones o el *disc_id* no
        se encuentra en ningún medio.
    """
    releases = resp.get("releases")
    if not releases:
        return None

    # Solo cuentan las ediciones que contienen este disco (con ?toc= la API
    # puede añadir coincidencias aproximadas que no lo tienen). Entre ellas:
    # menos CD primero (una caja de 16 CD nunca llegaría a estar completa),
    # luego con portada, luego el orden de MusicBrainz.
    def _medio_del_disco(release: dict) -> dict | None:
        for medio in release.get("media", []):
            if any(d.get("id") == disc_id for d in medio.get("discs", [])):
                return medio
        return None

    # *preferidas*: ediciones de álbumes ya presentes en la bandeja, para que
    # los discos de un mismo álbum caigan en la misma edición.
    candidatas = [
        (0 if r.get("id") in preferidas else 1,
         len([m for m in r.get("media", []) if _es_cd(m)]),
         0 if r.get("cover-art-archive", {}).get("front") is True else 1,
         orden, r)
        for orden, r in enumerate(releases) if _medio_del_disco(r) is not None
    ]
    if not candidatas:
        return None
    elegida = min(candidatas, key=lambda c: c[:4])[4]
    return _album_de(elegida, _medio_del_disco(elegida))


def _album_de(elegida: dict, medio_encontrado: dict) -> Album:
    """Album de la edición *elegida* para el medio (CD) *medio_encontrado*."""
    media = elegida.get("media", [])
    # Número de disco = orden entre los CD (un DVD delante no cuenta).
    cds = [m for m in media if _es_cd(m)]
    posicion_medio: int = next((i for i, m in enumerate(cds, 1) if m is medio_encontrado), 1)

    # Extraer pistas
    pistas: list[Pista] = []
    for t in medio_encontrado.get("tracks", []):
        # position siempre es un entero; number puede ser "A1" o "B2"
        numero = int(t.get("position") or t.get("number") or 0)
        titulo = t.get("title", "")
        artista = _acreditar(t.get("artist-credit", []))
        recording = t.get("recording", {})
        recording_id = recording.get("id") if recording else None
        pistas.append(Pista(
            numero=numero,
            titulo=titulo,
            artista=artista,
            recording_id=recording_id,
        ))

    # Metadatos del álbum
    artista = _acreditar(elegida.get("artist-credit", []))
    titulo = elegida.get("title", "")
    anio = _anio_desde_fecha(elegida.get("date"))
    release_id = elegida.get("id")
    artista_id = None
    ac = elegida.get("artist-credit", [])
    if ac:
        artista_id = ac[0].get("artist", {}).get("id")
    release_group_id = None
    rg = elegida.get("release-group", {})
    if rg:
        release_group_id = rg.get("id")

    return Album(
        artista=artista,
        titulo=titulo,
        anio=anio,
        release_id=release_id,
        artista_id=artista_id,
        release_group_id=release_group_id,
        medio=posicion_medio,
        medios_total=len([m for m in media if _es_cd(m)]) or 1,
        pistas=pistas,
    )


def medio_por_duraciones(release: dict, duraciones: list[float],
                         tolerancia: float = 3.0) -> dict | None:
    """El CD de *release* con tantas pistas como *duraciones* (segundos, de la
    TOC) y cada una a ±*tolerancia* s; None si ninguno cuadra."""
    for medio in release.get("media", []):
        pistas = medio.get("tracks") or []
        if not _es_cd(medio) or len(pistas) != len(duraciones):
            continue
        largos = [(t.get("length") or (t.get("recording") or {}).get("length")) for t in pistas]
        if all(l is not None and abs(l / 1000 - d) <= tolerancia
               for l, d in zip(largos, duraciones)):
            return medio
    return None


def album_desde_release(release: dict, duraciones: list[float]) -> Album | None:
    """Album de una edición buscada por nombre (Shazam), solo si su lista de
    pistas cuadra con la del disco: así no se etiqueta con otra edición."""
    medio = medio_por_duraciones(release, duraciones)
    return _album_de(release, medio) if medio is not None else None


def album_desconocido(
    n_pistas: int,
    cuando: datetime,
    cdtext: dict | None,
) -> Album:
    """Crea un :class:`Album` genérico para un CD no identificado.

    Sin CD-Text usa ``"CD desconocido"`` como artista y un título con la
    fecha y hora.  Con CD-Text usa los títulos proporcionados.

    Parameters
    ----------
    n_pistas:
        Número de pistas del disco.
    cuando:
        Fecha y hora (naive, hora local) en que se introdujo el CD.
    cdtext:
        Diccionario con la estructura
        ``{"artista": str, "titulo": str, "pistas": {int: str}}``, o ``None``.

    Returns
    -------
    Album
    """
    if cdtext:
        artista = cdtext.get("artista", "CD desconocido") or "CD desconocido"
        titulo = cdtext.get("titulo") or ""
        pistas_cdtext = cdtext.get("pistas", {})
    else:
        artista = "CD desconocido"
        titulo = ""
        pistas_cdtext = {}

    if not titulo:
        titulo = f"CD desconocido ({cuando.strftime('%Y-%m-%d %H:%M')})"

    pistas: list[Pista] = []
    for n in range(1, n_pistas + 1):
        titulo_pista = pistas_cdtext.get(n)
        if titulo_pista:
            pistas.append(Pista(
                numero=n,
                titulo=titulo_pista,
                artista=artista,
                recording_id=None,
            ))
        else:
            pistas.append(Pista(
                numero=n,
                titulo=f"Pista {n:02d}",
                artista=artista,
                recording_id=None,
            ))

    return Album(
        artista=artista,
        titulo=titulo,
        anio=None,
        release_id=None,
        artista_id=None,
        release_group_id=None,
        medio=1,
        medios_total=1,
        pistas=pistas,
    )


# ── Control de tasa ─────────────────────────────────────────────────────────

# Último instante en que se hizo una petición a MusicBrainz (epoch float).
_ultima_peticion: float = 0.0
_INTERVALO_MINIMO: float = 1.5  # segundos


def _esperar_tasa() -> None:
    """Espera lo necesario para respetar el intervalo mínimo entre peticiones."""
    global _ultima_peticion
    ahora = time.monotonic()
    espera = _ultima_peticion + _INTERVALO_MINIMO - ahora
    if espera > 0:
        time.sleep(espera)
    _ultima_peticion = time.monotonic()


# ── Funciones HTTP ───────────────────────────────────────────────────────────

_USER_AGENT = "cd-bandeja/1.0 (homelab)"


def consultar_discid(disc_id: str, toc: str) -> dict | None:
    """Consulta el endpoint ``/ws/2/discid/{id}`` de MusicBrainz.

    Parameters
    ----------
    disc_id:
        El disc ID calculado desde la TOC.
    toc:
        La tabla de contenidos (TOC) en formato ``primer-sector+
        offset1+offset2+...+ultimo-sector``.

    Returns
    -------
    dict | None
        La respuesta JSON parseada, o ``None`` si el disc ID no se encuentra
        (HTTP 404 o lista de ediciones vacía).
    """
    # python-discid separa la TOC con espacios; la API la quiere con «+».
    toc = "+".join(toc.split())
    url = (
        f"https://musicbrainz.org/ws/2/discid/{disc_id}"
        f"?toc={toc}"
        f"&inc=artist-credits+recordings+release-groups"
        f"&fmt=json"
    )

    try:
        with _abrir(url) as resp:
            datos = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return None
        raise
    # Otros fallos de red se propagan (URLError es OSError): el llamante
    # reintenta; no es lo mismo que «MusicBrainz no conoce el disco».

    # Un 200 con releases vacío también es «no encontrado»
    if not datos.get("releases"):
        return None

    return datos


def _abrir(url: str, intentos: int = 4):
    """urlopen con el User-Agent y la tasa de MusicBrainz, reintentando los 503
    (MusicBrainz los da a menudo cuando va cargado)."""
    for i in range(intentos):
        _esperar_tasa()
        try:
            return urllib.request.urlopen(
                urllib.request.Request(url, headers={"User-Agent": _USER_AGENT}), timeout=30)
        except urllib.error.HTTPError as e:
            if e.code != 503 or i == intentos - 1:
                raise
            time.sleep(3 * (i + 1))


def _get_json(url: str) -> dict:
    with _abrir(url) as resp:
        return json.loads(resp.read().decode("utf-8"))


def buscar_ediciones(artista: str, titulo: str, limite: int = 10) -> list[str]:
    """IDs de ediciones oficiales en CD de *titulo* de *artista*, en el orden de
    relevancia de MusicBrainz. Los fallos de red se propagan."""
    def esc(t: str) -> str:
        return t.replace("\\", "\\\\").replace('"', '\\"')
    q = urllib.parse.urlencode({"query": f'release:"{esc(titulo)}" AND artist:"{esc(artista)}"',
                                "limit": limite, "fmt": "json"})
    datos = _get_json(f"https://musicbrainz.org/ws/2/release?{q}")
    return [r["id"] for r in datos.get("releases", [])
            if r.get("status") == "Official"
            and any("CD" in (m.get("format") or "") for m in r.get("media", []))]


def edicion(release_id: str) -> dict:
    """La edición completa (pistas, duraciones, artistas, grupo)."""
    return _get_json(f"https://musicbrainz.org/ws/2/release/{release_id}"
                     "?inc=artist-credits+recordings+release-groups&fmt=json")


def portada(release_id: str) -> bytes | None:
    """Descarga la portada frontal de una edición desde Cover Art Archive.

    Parameters
    ----------
    release_id:
        MBID de la edición (*release*).

    Returns
    -------
    bytes | None
        Los bytes de la imagen JPEG (front-500), o ``None`` si no hay
        portada o falla la descarga.
    """
    url = f"https://coverartarchive.org/release/{release_id}/front-500"

    req = urllib.request.Request(url, headers={"User-Agent": _USER_AGENT})

    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            return resp.read()
    except (urllib.error.HTTPError, urllib.error.URLError, OSError):
        return None



