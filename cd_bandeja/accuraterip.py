"""Verificación con AccurateRip: ¿la pista leída es idéntica a la de otros?

AccurateRip guarda, por disco, las huellas (CRC v1 y v2) de cada pista que
han enviado los usuarios de EAC, dBpoweramp y otros. Si la huella de nuestra
lectura coincide con alguna, la lectura es exacta. Así se puede leer primero
deprisa (``cdparanoia -Z``) y solo repetir con paranoia completa si no
coincide (ver ripear.py).

Las huellas solo coinciden si la lectura está corregida con el desfase de la
unidad (``CD_BANDEJA_DESFASE``, +6 para el SE-208DB según DriveOffsets.bin
de AccurateRip, comprobado con un CD real el 2026-11-28).

Referencias: accuraterip-checksum de leo-bogert (CRC) y el crate ``cdtoc``
(ID del disco, formato del .bin).
"""

from __future__ import annotations

import array
import struct
import sys
import urllib.request
import wave
from pathlib import Path

_UA = "cd-bandeja/1.0 (homelab)"
_MASCARA = 0xFFFFFFFF
_RECORTE = 5 * 588          # 5 sectores: se ignoran al principio de la 1.ª y al final de la última


def _cddb(inicios: list[int], leadout: int) -> int:
    def cifras(n: int) -> int:
        return sum(int(c) for c in str(n))

    n = sum(cifras(o // 75) for o in inicios)
    t = leadout // 75 - inicios[0] // 75
    return ((n % 255) << 24) | (t << 8) | len(inicios)


def ids(toc: str, pistas_audio: int) -> tuple[str, str]:
    """Nombre ``dBAR-…`` y URL del .bin para la TOC de python-discid.

    *toc* es ``primera última leadout inicio1 … inicioN`` (sectores con los
    150 de pregap). Si hay más pistas que *pistas_audio* (CD Extra: la última
    es de datos), AccurateRip usa solo las de audio y como lead-out el inicio
    de la de datos menos 11400 sectores; el CDDB usa todas.
    """
    v = [int(x) for x in toc.replace("+", " ").split()]
    leadout, inicios = v[2], v[3:]
    audio = inicios[:pistas_audio]
    fin_audio = inicios[pistas_audio] - 11400 if pistas_audio < len(inicios) else leadout

    id1 = id2 = 0
    for i, o in enumerate(audio, 1):
        o -= 150
        id1 += o
        id2 += max(o, 1) * i
    fin = fin_audio - 150
    id1 = (id1 + fin) & _MASCARA
    id2 = (id2 + max(fin, 1) * (len(audio) + 1)) & _MASCARA

    nombre = f"dBAR-{len(audio):03d}-{id1:08x}-{id2:08x}-{_cddb(inicios, leadout):08x}"
    url = (f"http://www.accuraterip.com/accuraterip/"
           f"{id1 & 0xF:x}/{id1 >> 4 & 0xF:x}/{id1 >> 8 & 0xF:x}/{nombre}.bin")
    return nombre, url


def parsear(datos: bytes, n: int) -> list[set[int]] | None:
    """Huellas válidas por pista (índice 0 = pista 1), o None si no hay ninguna.

    El .bin son bloques (uno por tanda de envíos) de 13 bytes de ID y 9 por
    pista: confianza (1 byte), CRC (4), CRC del sector 450 (4, no se usa).
    No dice si cada CRC es v1 o v2: se compara con los dos.
    """
    tam = 13 + 9 * n
    huellas: list[set[int]] = [set() for _ in range(n)]
    for b in range(0, len(datos) - tam + 1, tam):
        for p in range(n):
            conf, crc, _ = struct.unpack_from("<BII", datos, b + 13 + 9 * p)
            if conf and crc:
                huellas[p].add(crc)
    return huellas if any(huellas) else None


def crc(muestras: array.array, pista: int, total: int) -> tuple[int, int]:
    """CRC v1 y v2 de AccurateRip de una pista (muestras estéreo de 32 bits)."""
    n = len(muestras)
    desde = _RECORTE if pista == 1 else 1
    hasta = n - _RECORTE if pista == total else n
    v1 = v2 = 0
    for pos in range(desde, hasta + 1):
        p = muestras[pos - 1] * pos
        v1 += p
        v2 += (p & _MASCARA) + (p >> 32)
    return v1 & _MASCARA, v2 & _MASCARA


def crc_wav(wav: Path, pista: int, total: int) -> tuple[int, int]:
    with wave.open(str(wav), "rb") as w:
        datos = w.readframes(w.getnframes())
    muestras = array.array("I")
    muestras.frombytes(datos[: len(datos) // 4 * 4])
    if sys.byteorder != "little":      # pragma: no cover - srv3 es x86
        muestras.byteswap()
    return crc(muestras, pista, total)


def consultar(toc: str, pistas_audio: int, abrir=urllib.request.urlopen) -> list[set[int]] | None:
    """Huellas del disco en AccurateRip, o None si no lo conoce o no responde.

    Que no esté no es un error: se lee con paranoia completa, como antes."""
    _, url = ids(toc, pistas_audio)
    try:
        with abrir(urllib.request.Request(url, headers={"User-Agent": _UA}), timeout=20) as r:
            datos = r.read()
    except (OSError, ValueError):       # HTTPError/URLError/timeout son OSError
        return None
    return parsear(datos, pistas_audio)
