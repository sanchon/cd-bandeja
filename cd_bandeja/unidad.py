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
        Un :class:`Disco` si hay un disco en la bandeja (``pistas=0`` si no
        tiene audio: CD de datos, DVD), o ``None`` si no hay disco.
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
    # cdparanoia escribe la tabla de pistas en stderr
    pistas_audio = contar_pistas_audio((proc.stdout or "") + (proc.stderr or ""))

    # CD de datos o DVD: Disco con pistas=0 (el vigilante lo ignora y lo
    # registra una sola vez).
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
# Formato de cd-info (libcdio), sacado de las cadenas del binario:
#   CD-TEXT for Disc:            /   CD-TEXT for Track  1:
#   \tTITLE: ...                 /   \tPERFORMER: ...
#   No CD-TEXT on Disc.
_RE_CDTEXT_BLOQUE = re.compile(r"^CD-TEXT for (?:(?P<disco>Disc)|Track\s+(?P<num>\d+)):\s*$", re.MULTILINE)
_RE_CDTEXT_CAMPO = re.compile(r"^\t(?P<campo>[A-Z_]+): ?(?P<valor>.*)$")


def parsear_cdtext(salida: str) -> dict | None:
    """Extrae el CD-Text de la salida de ``cd-info``.

    Devuelve ``{"artista": str, "titulo": str, "pistas": {int: str}}``, o
    ``None`` si el disco no tiene CD-Text.
    """
    artista = titulo = ""
    pistas: dict[int, str] = {}
    bloques = list(_RE_CDTEXT_BLOQUE.finditer(salida))
    for k, m in enumerate(bloques):
        fin = bloques[k + 1].start() if k + 1 < len(bloques) else len(salida)
        campos: dict[str, str] = {}
        for linea in salida[m.end():fin].splitlines():
            c = _RE_CDTEXT_CAMPO.match(linea)
            if c:
                campos[c.group("campo")] = c.group("valor").strip()
            elif linea.strip():
                break  # fin del bloque de campos
        if m.group("disco"):
            artista = campos.get("PERFORMER", "")
            titulo = campos.get("TITLE", "")
        elif campos.get("TITLE"):
            pistas[int(m.group("num"))] = campos["TITLE"]
    if not (artista or titulo or pistas):
        return None
    return {"artista": artista, "titulo": titulo, "pistas": pistas}


def leer_cdtext(dev: str, run=subprocess.run) -> dict | None:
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
    try:
        proc = run(
            # Sin --no-tracks: el CD-Text de cada pista va con la información de pistas.
            ["cd-info", "--no-device-info", "--no-disc-mode", "--no-ioctl",
             "--no-analyze", f"--cdrom-device={dev}"],
            capture_output=True,
            text=True,
            timeout=90,
        )
    except (subprocess.TimeoutExpired, OSError):
        return None     # sin CD-Text: el disco sigue como «CD desconocido»
    # cd-info puede devolver rc≠0 y aun así haber leído CD-Text
    return parsear_cdtext(proc.stdout)


# ── Abrir la bandeja ───────────────────────────────────────────────────────

CDROMEJECT = 0x5309
CDROM_LOCKDOOR = 0x5329


def expulsar(dev: str, ioctl=None, abrir=None, cerrar=None) -> bool:
    """Abre la bandeja: desbloquea la puerta (tras leer queda bloqueada y
    CDROMEJECT devuelve ≠0 sin error) y expulsa. Un fallo solo se registra."""
    import fcntl
    import os

    ioctl, abrir, cerrar = ioctl or fcntl.ioctl, abrir or os.open, cerrar or os.close
    try:
        fd = abrir(dev, os.O_RDONLY | os.O_NONBLOCK)
        try:
            ioctl(fd, CDROM_LOCKDOOR, 0)
            r = ioctl(fd, CDROMEJECT, 0)
        finally:
            cerrar(fd)
    except OSError as e:
        r = e
    if r != 0:
        print(f"no pude abrir la bandeja: {r}", flush=True)
        return False
    return True


# ── Para Shazam: duraciones y fragmentos ───────────────────────────────────


def duraciones(toc: str, pistas_audio: int) -> list[float]:
    """Segundos de cada pista de audio según la TOC de python-discid."""
    v = [int(x) for x in toc.replace("+", " ").split()]
    leadout, inicios = v[2], v[3:]
    fin = inicios[pistas_audio] - 11400 if pistas_audio < len(inicios) else leadout
    limites = inicios[:pistas_audio] + [fin]
    return [(b - a) / 75 for a, b in zip(limites, limites[1:])]


def leer_fragmento(dev: str, n: int, wav, duracion: float, desde: int = 30,
                   segundos: int = 12, run=subprocess.run) -> bool:
    """Lee *segundos* de la pista *n* desde el segundo *desde* (o desde el
    principio si es corta), deprisa y sin paranoia: es solo para Shazam."""
    if duracion < desde + segundos + 1:
        desde = 0

    def marca(s: int) -> str:
        return f"{n}[{s // 60}:{s % 60:02d}.00]"

    try:
        proc = run(["cdparanoia", "-Z", "-d", dev, f"{marca(desde)}-{marca(desde + segundos)}",
                    str(wav)], capture_output=True, text=True, timeout=120)
    except (subprocess.TimeoutExpired, OSError):
        return False
    return proc.returncode == 0
