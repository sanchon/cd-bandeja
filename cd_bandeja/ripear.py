"""Ripeo de una pista de audio con cdparanoia.

La estrategia es de dos intentos: primero con ``-X`` (abortar ante errores
de lectura) y, si falla, sin ``-X`` (aceptar imperfecciones).  Nunca se
expulsa el disco (sin ``-e``).
"""

from __future__ import annotations

import subprocess
from pathlib import Path


def ripear_pista(dev: str, n: int, wav: Path, run=subprocess.run) -> str:
    """Ripea la pista *n* del dispositivo *dev* a un fichero WAV.

    La estrategia es de dos intentos:

    1. ``cdparanoia -X -d dev n wav`` (aborta si hay saltos/errores).
    2. Si el primero falla (rc≠0 o timeout), reintenta con
       ``cdparanoia -d dev n wav`` (más permisivo).

    Parameters
    ----------
    dev:
        Ruta al dispositivo de bloque.
    n:
        Número de pista (1-based).
    wav:
        Ruta de destino para el fichero WAV.
    run:
        Función que ejecuta comandos (por defecto :func:`subprocess.run`).
        Inyectable para tests.

    Returns
    -------
    str
        ``"ok"`` si el primer intento salió limpio,
        ``"con_errores"`` si el segundo intento rescató la pista,
        ``"fallo"`` si los dos intentos fallaron o agotaron el tiempo.
    """
    timeout = 900  # 15 minutos por pista

    # ── Primer intento: con -X (abortar ante saltos) ─────────────────────
    try:
        proc1 = run(
            ["cdparanoia", "-X", "-d", dev, str(n), str(wav)],
            capture_output=True,
            text=True,
            timeout=timeout,
        )
        if proc1.returncode == 0:
            return "ok"
    except subprocess.TimeoutExpired:
        pass  # Pasa al segundo intento

    # ── Segundo intento: sin -X (más permisivo) ─────────────────────────
    try:
        proc2 = run(
            ["cdparanoia", "-d", dev, str(n), str(wav)],
            capture_output=True,
            text=True,
            timeout=timeout,
        )
        if proc2.returncode == 0:
            return "con_errores"
    except subprocess.TimeoutExpired:
        pass

    return "fallo"
