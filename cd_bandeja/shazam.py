"""Reconocer con Shazam un CD que MusicBrainz no conoce por su disc ID.

1. Se leen ~12 s del centro de las primeras pistas y se pasan a Shazam
   (shazamio: API interna, no oficial, la misma que usa vinilo-reconocer; si
   deja de funcionar el disco queda como «CD desconocido», como antes).
2. Se buscan en MusicBrainz los álbumes que ha dicho Shazam (primero el más
   repetido) y se usa la primera edición en CD cuya lista de pistas cuadra
   con la TOC (número de pistas y duraciones): el disco queda como conocido.
3. Si no, el vigilante reconoce cada pista al ripearla (título y artista),
   y el álbum sigue como «CD desconocido».
"""

from __future__ import annotations

import asyncio
import logging
from collections import Counter
from pathlib import Path
from typing import Callable

from cd_bandeja.musicbrainz import Album, album_desde_release
from cd_bandeja.nombres import normalizar

PISTAS_A_ESCUCHAR = 3
EDICIONES_A_MIRAR = 15      # en total; cada una es una petición a MusicBrainz (≥1,5 s)
POR_ALBUM = 6               # ediciones de cada álbum que dijo Shazam

logging.getLogger("asyncio").setLevel(logging.CRITICAL)   # ruido de aiohttp


def interpretar(resultado: dict) -> dict | None:
    """{"titulo", "artista", "album"} del resultado de shazamio, o None."""
    tr = (resultado or {}).get("track") or {}
    if not tr.get("title"):
        return None
    album = ""
    for sec in tr.get("sections", []):
        if sec.get("type") == "SONG":
            for m in sec.get("metadata", []):
                if m.get("title") == "Album":
                    album = m.get("text") or ""
    return {"titulo": tr["title"], "artista": tr.get("subtitle", ""), "album": album}


async def _shazam(datos: bytes) -> dict:      # pragma: no cover - red
    from shazamio import Shazam
    return await Shazam().recognize(datos)


def reconocer(wav: Path, reconocedor: Callable = _shazam) -> dict | None:
    """Lo que Shazam dice del WAV, o None si no lo sabe o falla."""
    try:
        return interpretar(asyncio.run(reconocedor(Path(wav).read_bytes())))
    except Exception:       # red, 429, cambios en la API no oficial…
        return None


def candidatos(oidos: list[dict | None]) -> list[tuple[str, str]]:
    """(artista, álbum) que ha dicho Shazam, del más repetido al menos.

    No basta con el mayoritario: en un recopilatorio Shazam suele dar el álbum
    original de cada canción («Diamond Life» en «The Best of Sade»). Manda la
    TOC (ver album_por_shazam)."""
    votos: Counter = Counter()
    original: dict = {}
    for o in oidos:
        if not o or not o.get("album") or not o.get("artista"):
            continue
        clave = (normalizar(o["artista"]), normalizar(o["album"]))
        votos[clave] += 1
        original.setdefault(clave, (o["artista"], o["album"]))
    return [original[c] for c, _ in votos.most_common()]


def album_por_shazam(oidos: list[dict | None], duraciones: list[float],
                     buscar: Callable[[str, str], list[str]],
                     edicion: Callable[[str], dict | None]) -> Album | None:
    """El álbum de MusicBrainz que encaja con lo oído y con la TOC, o None.

    La TOC es la garantía: solo vale una edición con el mismo número de pistas
    y las mismas duraciones (±3 s cada una)."""
    mirados = 0
    try:
        for artista, titulo in candidatos(oidos):
            for rid in buscar(artista, titulo)[:POR_ALBUM]:
                if mirados >= EDICIONES_A_MIRAR:
                    return None
                mirados += 1
                rel = edicion(rid)
                album = album_desde_release(rel, duraciones) if rel else None
                if album is not None:
                    return album
    except OSError:
        return None
    return None


def recortar(wav: Path, destino: Path, desde: int = 30, segundos: int = 12) -> None:
    """Copia a *destino* *segundos* del WAV desde *desde* (o desde el principio
    si la pista es corta): Shazam solo necesita un trozo."""
    import wave
    with wave.open(str(wav), "rb") as w:
        params, total, fr = w.getparams(), w.getnframes(), w.getframerate()
        if total < (desde + segundos) * fr:
            desde = 0
        w.setpos(desde * fr)
        datos = w.readframes(segundos * fr)
    with wave.open(str(destino), "wb") as w:
        w.setparams(params)
        w.writeframes(datos)


def reconocer_pista(wav: Path) -> dict | None:       # pragma: no cover - red
    trozo = Path(wav).with_suffix(".trozo.wav")
    try:
        recortar(wav, trozo)
        return reconocer(trozo)
    except Exception:
        return None
    finally:
        trozo.unlink(missing_ok=True)
