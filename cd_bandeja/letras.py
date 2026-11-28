"""Letras de LrcLib (la misma fuente que el complemento «Lyrics» de Jellyfin).

El vigilante las guarda junto a cada pista (``NN Título.lrc`` si están
sincronizadas, ``.txt`` si solo hay texto) antes de avisar a Jellyfin, que
las lee como letras externas. Así salen a la vez que la canción: el
complemento solo las busca en su tarea programada («Descargar letras
faltantes»). Si no hay letra o LrcLib no responde, la pista se queda sin ella.
"""

from __future__ import annotations

import json
import urllib.parse
import urllib.request
import wave
from pathlib import Path

_UA = "cd-bandeja/1.0 (homelab)"


def duracion(wav: Path) -> float | None:
    """Segundos de audio del WAV, o None si no se puede leer."""
    try:
        with wave.open(str(wav), "rb") as w:
            return w.getnframes() / w.getframerate()
    except (OSError, EOFError, wave.Error):
        return None


def buscar(artista: str, titulo: str, album: str, segundos: float | None,
           abrir=urllib.request.urlopen) -> tuple[str, str] | None:
    """(texto, extensión) de la letra, o None.

    LrcLib necesita la duración (admite ±2 s) para dar con la versión buena.
    """
    if not segundos:
        return None
    q = urllib.parse.urlencode({"artist_name": artista, "track_name": titulo,
                                "album_name": album, "duration": round(segundos)})
    req = urllib.request.Request(f"https://lrclib.net/api/get?{q}", headers={"User-Agent": _UA})
    try:
        with abrir(req, timeout=15) as r:
            datos = json.loads(r.read().decode("utf-8"))
    except (OSError, ValueError):
        return None
    if datos.get("instrumental"):
        return None
    for clave, ext in (("syncedLyrics", ".lrc"), ("plainLyrics", ".txt")):
        texto = (datos.get(clave) or "").strip()
        if texto:
            return texto, ext
    return None
