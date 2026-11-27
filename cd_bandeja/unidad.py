"""Funciones de bajo nivel para interactuar con la unidad de CD/DVD:
resolver el dispositivo, leer la TOC, contar pistas de audio y extraer CD-Text.

Usa ``discid`` para la TOC y el disc ID, ``cdparanoia -Q`` para distinguir
pistas de audio de las de datos, y ``cd-info`` para el CD-Text.
"""

from __future__ import annotations

import glob
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path

import discid

# ── Constante ────────────────────────────────────────────────────────────────

# Patrón por defecto para encontrar el grabador USB de srv3.
# El nombre estable sobrevive a replugs y cambios de /dev/srN.
CD_BANDEJA_DISPOSITIVO = "/dev/disk/by-id/usb-TSSTcorp_CDDVDW_SE-208DB_*"


# ── Dataclass ────────────────────────────────────────────────────────────────


@dataclass
class Disco:
    """Información básica de un disco en la bandeja.

    Atributos
    ---------
    disc_id:
        Disc ID de MusicBrainz (calculado desde la TOC).
    toc:
        Tabla de contenidos en formato ``primer-sector+offset1+...+último-sector``.
    pistas:
        Número de pistas de audio detectadas por cdparanoia.
    """

    disc_id: str
    toc: str
    pistas: int


# ── Resolución del dispositivo ──────────────────────────────────────────────


def resolver_dispositivo(patron: str = CD_BANDEJA_DISPOSITIVO) -> str | None:
    """Devuelve la primera coincidencia del glob *patron* que no acabe en
    ``-partN`` (particiones), o ``None`` si no hay ninguna.

    El glob se expande con :func:`glob.glob` y los resultados se ordenan
    para que el comportamiento sea determinista.
    """
    candidatos = sorted(glob.glob(patron))
    for c in candidatos:
        # Ignorar las que acaban en -part seguido de dígitos
        if not re.search(r"-part\d+$", c):
            return c
    return None


# ── Conteo de pistas de audio (cdparanoia -Q) ───────────────────────────────


# Expresión regular para las líneas de pista en la salida de cdparanoia -Q.
# Formato: "  N.   sectores [MM:SS.FF]   sectores [MM:SS.FF]    no   no  2"
_RE_LINEA_PISTA = re.compile(
    r"^\s*(?P<num>\d+)\."
    r"\s+(?P<length>\d+)\s+\[(?P<length_mm>\d+):(?P<length_ss>\d+)\.\d+\]"
    r"\s+(?P<begin>\d+)\s+\[(?P<begin_mm>\d+):(?P<begin_ss>\d+)\.\d+\]",
    re.MULTILINE,
)


def contar_pistas_audio(salida_q: str) -> int:
    """Cuenta las pistas de audio en la salida de ``cdparanoia -Q``.

    Parameters
    ----------
    salida_q:
        La salida estándar completa de ``cdparanoia -Q``.

    Returns
    -------
    int
        Número de pistas de audio (0 si el disco es de datos o no tiene audio).
    """
    pistas = _RE_LINEA_PISTA.findall(salida_q)
    return len(pistas)


# ── Lectura del disco ───────────────────────────────────────────────────────


def leer_disco(
    dev: str,
    run=subprocess.run,
    leer=discid.read,
) -> Disco | None:
    """Lee la TOC del dispositivo *dev* y cuenta las pistas de audio.

    Parameters
    ----------
    dev:
        Ruta al dispositivo de bloque (p. ej. ``/dev/sr0``).
    run:
        Función que ejecuta comandos (por defecto :func:`subprocess.run`).
        Inyectable para tests.
    leer:
        Función que lee la TOC (por defecto :func:`discid.read`).
        Inyectable para tests.

    Returns
    -------
    Disco | None
        Un :class:`Disco` si hay un CD de audio en la bandeja, o ``None`` si
        no hay disco o no tiene pistas de audio (CD de datos, DVD).
    """
    # Leer la TOC con discid
    try:
        d = leer(dev)
    except discid.DiscError:
        return None

    # Ejecutar cdparanoia -Q para contar pistas de audio
    proc = run(
        ["cdparanoia", "-Q", "-d", dev],
        capture_output=True,
        text=True,
        timeout=30,
    )
    # cdparanoia -Q puede devolver rc≠0 incluso con disco (p. ej. permisos),
    # pero la salida sigue siendo parseable.
    pistas_audio = contar_pistas_audio(proc.stdout)

    if pistas_audio == 0:
        # CD de datos o DVD: sin pistas de audio
        return None

    return Disco(
        disc_id=d.id,
        toc=d.toc_string,
        pistas=pistas_audio,
    )


# ── CD-Text (cd-info) ──────────────────────────────────────────────────────

# Busca el bloque CD-Text en la salida de cd-info.
# Formato:
#   CD-Text:
#     PERFORMER "Artist Name"
#     TITLE "Album Title"
#     TRACK 1 "Track Title"
#     ...
_RE_CDTEXT_PERFORMER = re.compile(r'^\s*PERFORMER\s+"(?P<valor>[^"]*)"', re.MULTILINE)
_RE_CDTEXT_TITLE = re.compile(r'^\s*TITLE\s+"(?P<valor>[^"]*)"', re.MULTILINE)
_RE_CDTEXT_TRACK = re.compile(r'^\s*TRACK\s+(?P<num>\d+)\s+"(?P<valor>[^"]*)"', re.MULTILINE)


def parsear_cdtext(salida: str) -> dict | None:
    """Extrae CD-Text de la salida de ``cd-info``.

    Parameters
    ----------
    salida:
        Salida estándar completa de ``cd-info``.

    Returns
    -------
    dict | None
        Diccionario ``{"artista": str, "titulo": str, "pistas": {int: str}}``,
        o ``None`` si el disco no tiene CD-Text.
    """
    # cd-info indica que no hay CD-Text con "CD-Text: not present"
    if "CD-Text: not present" in salida:
        return None

    # Buscar el bloque CD-Text
    inicio = salida.find("CD-Text:")
    if inicio == -1:
        return None

    # Si encontró "CD-Text:" pero no es "not present", es "detected" u otro.
    # Extraemos el bloque desde CD-Text: hasta el final o hasta una sección nueva.
    bloque = salida[inicio:]

    # Buscar PERFORMER
    m_perf = _RE_CDTEXT_PERFORMER.search(bloque)
    artista = m_perf.group("valor") if m_perf else None

    # Buscar TITLE
    m_tit = _RE_CDTEXT_TITLE.search(bloque)
    titulo = m_tit.group("valor") if m_tit else None

    # Buscar TRACKs
    pistas: dict[int, str] = {}
    for m in _RE_CDTEXT_TRACK.finditer(bloque):
        num = int(m.group("num"))
        pistas[num] = m.group("valor")

    # Si no hay ni artista, ni título, ni pistas, no hay CD-Text real
    if artista is None and titulo is None and not pistas:
        return None

    return {
        "artista": artista or "",
        "titulo": titulo or "",
        "pistas": pistas,
    }


def leer_cdtext(dev: str) -> dict | None:
    """Ejecuta ``cd-info`` sobre *dev* y extrae el CD-Text.

    Parameters
    ----------
    dev:
        Ruta al dispositivo de bloque.

    Returns
    -------
    dict | None
        El CD-Text parseado, o ``None`` si no hay.
    """
    proc = subprocess.run(
        ["cd-info", "--no-device-info", "--no-disc-mode", "--no-ioctl",
         "--no-analyze", "--no-tracks", "--cdrom-device", dev],
        capture_output=True,
        text=True,
        timeout=30,
    )
    # cd-info puede devolver rc≠0 y aun así haber leído CD-Text
    return parsear_cdtext(proc.stdout)
