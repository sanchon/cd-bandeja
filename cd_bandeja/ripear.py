"""Ripeo de una pista de audio con cdparanoia.

Si AccurateRip conoce el disco (*huellas*), primero se lee deprisa y sin
paranoia (``-Z``, ~4,5× en el SE-208 frente a ~2× con paranoia) y se compara
la huella: si coincide, la pista es exacta y se acabó. Si no coincide, o no
hay huellas, se sigue como siempre: ``-X`` (abortar ante errores de lectura)
y, si falla, sin ``-X`` (aceptar imperfecciones). Toda lectura va corregida
con el desfase de la unidad (``-O``). cdparanoia no abre la bandeja (sin ``-e``): eso lo decide el vigilante.
"""

from __future__ import annotations

import subprocess
import wave
from pathlib import Path

from cd_bandeja.accuraterip import crc_wav

TIMEOUT = 900  # 15 minutos por pista


def _leer(run, opciones: list[str], dev: str, n: int, wav: Path,
          corregir: int = 0) -> bool:
    try:
        proc = run(["cdparanoia", *opciones, "-d", dev, str(n), str(wav)],
                   capture_output=True, text=True, timeout=TIMEOUT)
    except subprocess.TimeoutExpired:
        return False
    if proc.returncode != 0:
        return False
    if corregir:
        desplazar(wav, corregir)
    return True


def desplazar(wav: Path, desfase: int) -> None:
    """Corrige *desfase* muestras dentro del WAV, con silencio en el hueco.

    Es lo que haría ``-O`` si la unidad pudiera leer fuera del área de audio
    (lead-out con desfase positivo, lead-in con negativo); EAC sin
    «overread» rellena igual. AccurateRip no cuenta esas muestras."""
    with wave.open(str(wav), "rb") as w:
        params = w.getparams()
        datos = w.readframes(w.getnframes())
    hueco = bytes(4 * abs(desfase))
    datos = datos[4 * desfase:] + hueco if desfase > 0 else hueco + datos[:4 * desfase]
    with wave.open(str(wav), "wb") as w:
        w.setparams(params)
        w.writeframes(datos)


def ripear_pista(dev: str, n: int, wav: Path, huellas: list[set[int]] | None = None,
                 run=subprocess.run, desfase: int = 0, huella=crc_wav,
                 total: int | None = None) -> str:
    """Ripea la pista *n* de *dev* a *wav*.

    Devuelve ``"verificada"`` (coincide con AccurateRip), ``"ok"`` (paranoia
    limpia, sin poder verificar), ``"con_errores"`` (solo salió sin ``-X``) o
    ``"fallo"``. *huellas* es la lista de :func:`accuraterip.consultar`
    (índice 0 = pista 1); *huella* calcula (v1, v2) de un WAV.
    """
    total = total or (len(huellas) if huellas else None)
    # La pista del extremo hacia el que apunta el desfase no se lee con -O:
    # pediría sectores fuera del disco y la unidad se queda golpeando.
    extremo = bool(desfase) and total is not None and n == (total if desfase > 0 else 1)
    o = ["-O", str(desfase)] if desfase and not extremo else []

    def coincide() -> bool:
        if not huellas or n > len(huellas):
            return False
        return bool(set(huella(wav, n, len(huellas))) & huellas[n - 1])

    c = desfase if extremo else 0
    if huellas and _leer(run, ["-Z", *o], dev, n, wav, c) and coincide():
        return "verificada"
    if _leer(run, ["-X", *o], dev, n, wav, c):
        return "verificada" if coincide() else "ok"
    if _leer(run, o, dev, n, wav, c):
        return "verificada" if coincide() else "con_errores"
    return "fallo"
