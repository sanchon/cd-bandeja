"""Tests para el módulo ripear.py: ripear_pista.

Se usa un ``run`` falso que registra los argumentos de cada llamada para
verificar que nunca se pasa ``-e`` ni ``eject``.
"""

import subprocess
from pathlib import Path

from cd_bandeja.ripear import ripear_pista


# ── Helpers: run falso ──────────────────────────────────────────────────────

class _RunRecorder:
    """Registra las llamadas y permite configurar resultados por llamada."""

    def __init__(self, resultados: list[subprocess.CompletedProcess]):
        self.resultados = resultados
        self.llamadas: list[tuple] = []  # (args, kwargs)
        self._indice = 0

    def __call__(self, args, **kwargs):
        self.llamadas.append((args, kwargs))
        if self._indice < len(self.resultados):
            res = self.resultados[self._indice]
            self._indice += 1
            return res
        # Por defecto: éxito
        return subprocess.CompletedProcess(
            args=args, returncode=0, stdout="", stderr=""
        )


# ── Tests ───────────────────────────────────────────────────────────────────

def test_ripear_ok():
    """El primer intento (con -X) sale bien: devuelve 'ok'."""
    rec = _RunRecorder([
        subprocess.CompletedProcess(
            args=["cdparanoia", "-X", "-d", "/dev/fake", "1", "/tmp/track.wav"],
            returncode=0, stdout="", stderr="",
        ),
    ])
    wav = Path("/tmp/track.wav")

    resultado = ripear_pista("/dev/fake", 1, wav, run=rec)

    assert resultado == "ok"
    # Solo una llamada (el primer intento bastó)
    assert len(rec.llamadas) == 1
    # Verificar que los argumentos NO contienen -e ni eject
    args_planos = " ".join(str(a) for a in rec.llamadas[0][0])
    assert "-e" not in args_planos
    assert "eject" not in args_planos
    # Verificar que lleva -X
    assert "-X" in rec.llamadas[0][0]


def test_ripear_con_errores():
    """El primer intento (-X) falla (rc≠0), el segundo (sin -X) va bien."""
    rec = _RunRecorder([
        subprocess.CompletedProcess(
            args=["cdparanoia", "-X", "-d", "/dev/fake", "2", "/tmp/track.wav"],
            returncode=1, stdout="", stderr="skip error",
        ),
        subprocess.CompletedProcess(
            args=["cdparanoia", "-d", "/dev/fake", "2", "/tmp/track.wav"],
            returncode=0, stdout="", stderr="",
        ),
    ])
    wav = Path("/tmp/track.wav")

    resultado = ripear_pista("/dev/fake", 2, wav, run=rec)

    assert resultado == "con_errores"
    assert len(rec.llamadas) == 2

    # Primera llamada: con -X
    assert "-X" in rec.llamadas[0][0]
    # Segunda llamada: sin -X
    assert "-X" not in rec.llamadas[1][0]

    # Ninguna lleva -e ni eject
    for args, _kwargs in rec.llamadas:
        args_planos = " ".join(str(a) for a in args)
        assert "-e" not in args_planos
        assert "eject" not in args_planos


def test_ripear_fallo():
    """Los dos intentos fallan (rc≠0): devuelve 'fallo'."""
    rec = _RunRecorder([
        subprocess.CompletedProcess(
            args=["cdparanoia", "-X", "-d", "/dev/fake", "3", "/tmp/track.wav"],
            returncode=1, stdout="", stderr="error",
        ),
        subprocess.CompletedProcess(
            args=["cdparanoia", "-d", "/dev/fake", "3", "/tmp/track.wav"],
            returncode=1, stdout="", stderr="error",
        ),
    ])
    wav = Path("/tmp/track.wav")

    resultado = ripear_pista("/dev/fake", 3, wav, run=rec)

    assert resultado == "fallo"
    assert len(rec.llamadas) == 2


def test_ripear_timeout():
    """El primer intento agota el timeout y el segundo también: 'fallo'."""
    def run_timeout(args, **kwargs):
        raise subprocess.TimeoutExpired(cmd=args, timeout=kwargs.get("timeout", 900))

    wav = Path("/tmp/track.wav")

    resultado = ripear_pista("/dev/fake", 4, wav, run=run_timeout)

    assert resultado == "fallo"


def test_ripear_timeout_primero_luego_ok():
    """Timeout con -X, pero el segundo intento va bien: 'con_errores'."""
    llamadas = []

    def run_mixed(args, **kwargs):
        llamadas.append((args, kwargs))
        if "-X" in args:
            raise subprocess.TimeoutExpired(cmd=args, timeout=kwargs.get("timeout", 900))
        else:
            return subprocess.CompletedProcess(
                args=args, returncode=0, stdout="", stderr=""
            )

    wav = Path("/tmp/track.wav")

    resultado = ripear_pista("/dev/fake", 5, wav, run=run_mixed)

    assert resultado == "con_errores"
    assert len(llamadas) == 2

    # Ninguna lleva -e ni eject
    for args, _kwargs in llamadas:
        args_planos = " ".join(str(a) for a in args)
        assert "-e" not in args_planos
        assert "eject" not in args_planos


def test_ripear_nunca_expulsa_en_args():
    """Verificación explícita: ningún comando lanzado contiene 'eject' ni '-e'."""
    rec = _RunRecorder([
        subprocess.CompletedProcess(
            args=["cdparanoia", "-X", "-d", "/dev/fake", "1", "/tmp/t.wav"],
            returncode=1, stdout="", stderr="",
        ),
        subprocess.CompletedProcess(
            args=["cdparanoia", "-d", "/dev/fake", "1", "/tmp/t.wav"],
            returncode=0, stdout="", stderr="",
        ),
    ])
    wav = Path("/tmp/t.wav")

    ripear_pista("/dev/fake", 1, wav, run=rec)

    for args, _kwargs in rec.llamadas:
        for arg in args:
            arg_str = str(arg)
            assert arg_str != "-e"
            assert "eject" not in arg_str.lower()
