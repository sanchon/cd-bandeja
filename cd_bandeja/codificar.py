"""Codificación de un WAV a ALAC (.m4a) con ffmpeg y etiquetado con mutagen.

La función :func:`codificar` recibe un fichero WAV, lo convierte a ALAC en
un fichero temporal dentro de ``raiz/.trabajo/`` (para que Jellyfin no vea
ficheros a medias), le incrusta las etiquetas y la portada, y finalmente lo
mueve atómicamente al destino con :func:`os.replace`.
"""

from __future__ import annotations

import os
import subprocess
import uuid
from pathlib import Path

from mutagen.mp4 import MP4, MP4Cover

from cd_bandeja.musicbrainz import Album, Pista


def _formato_portada(portada: bytes) -> int:
    """Detecta el formato de imagen a partir de los bytes mágicos.

    Parameters
    ----------
    portada:
        Bytes de la imagen.

    Returns
    -------
    int
        ``MP4Cover.FORMAT_JPEG`` o ``MP4Cover.FORMAT_PNG``.
    """
    if portada[:2] == b"\xff\xd8":
        return MP4Cover.FORMAT_JPEG
    if portada[:8] == b"\x89PNG\r\n\x1a\n":
        return MP4Cover.FORMAT_PNG
    # Por defecto asumimos JPEG (Cover Art Archive siempre devuelve JPEG)
    return MP4Cover.FORMAT_JPEG


def codificar(
    wav: Path,
    destino: Path,
    album: Album,
    pista: Pista,
    portada: bytes | None,
) -> None:
    """Codifica un fichero WAV a ALAC (.m4a) con etiquetas y portada.

    El fichero temporal se crea en ``raiz/.trabajo/``, donde ``raiz`` se
    calcula como ``destino.parent.parent.parent`` (estructura
    ``raiz/<Artista>/<Álbum>/NN Título.m4a``).  Al terminar la codificación
    y el etiquetado, el temporal se mueve atómicamente a *destino* con
    :func:`os.replace`.  Si algo falla, se borra el temporal y se propaga
    la excepción.

    Parameters
    ----------
    wav:
        Ruta al fichero WAV de entrada (ripeado por cdparanoia).
    destino:
        Ruta final del .m4a dentro de la carpeta del álbum.
    album:
        Metadatos del álbum (artista, título, año, MBIDs…).
    pista:
        Metadatos de la pista (número, título, artista, recording ID…).
    portada:
        Bytes de la portada (JPEG o PNG), o ``None`` si no hay.
    """
    raiz = destino.parent.parent.parent
    trabajo = raiz / ".trabajo"
    trabajo.mkdir(parents=True, exist_ok=True)

    # Nombre único para el temporal (evita colisiones entre pistas)
    temp_m4a = trabajo / f"temp_{uuid.uuid4().hex}.m4a"

    try:
        # ── Codificar con ffmpeg ─────────────────────────────────────────
        subprocess.run(
            [
                "ffmpeg", "-y",
                "-i", str(wav),
                "-c:a", "alac",
                "-map_metadata", "-1",   # no copiar metadatos del WAV
                str(temp_m4a),
            ],
            check=True,
            capture_output=True,
        )

        # ── Etiquetar con mutagen ────────────────────────────────────────
        mp4 = MP4(str(temp_m4a))

        # Etiquetas estándar
        mp4.tags["\xa9nam"] = pista.titulo          # ©nam
        mp4.tags["\xa9ART"] = pista.artista          # ©ART
        mp4.tags["aART"] = album.artista             # aART
        mp4.tags["\xa9alb"] = album.titulo           # ©alb

        if album.anio:
            mp4.tags["\xa9day"] = album.anio          # ©day

        total_pistas = len(album.pistas)
        mp4.tags["trkn"] = [(pista.numero, total_pistas)]
        mp4.tags["disk"] = [(album.medio, album.medios_total)]

        # Portada
        if portada is not None:
            fmt = _formato_portada(portada)
            mp4.tags["covr"] = [MP4Cover(portada, imageformat=fmt)]

        # Etiquetas libres de MusicBrainz (solo si el ID existe)
        if album.release_id:
            mp4.tags["----:com.apple.iTunes:MusicBrainz Album Id"] = [
                album.release_id.encode("utf-8")
            ]
        if album.artista_id:
            mp4.tags["----:com.apple.iTunes:MusicBrainz Artist Id"] = [
                album.artista_id.encode("utf-8")
            ]
        if album.release_group_id:
            mp4.tags["----:com.apple.iTunes:MusicBrainz Release Group Id"] = [
                album.release_group_id.encode("utf-8")
            ]
        if pista.recording_id:
            mp4.tags["----:com.apple.iTunes:MusicBrainz Track Id"] = [
                pista.recording_id.encode("utf-8")
            ]

        mp4.save()

        # ── Mover atómicamente al destino ────────────────────────────────
        os.replace(str(temp_m4a), str(destino))

    except Exception:
        # Limpiar el temporal si algo falla
        if temp_m4a.exists():
            temp_m4a.unlink(missing_ok=True)
        raise
