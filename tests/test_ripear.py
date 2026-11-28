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


# ── AccurateRip: lectura rápida verificada ──────────────────────────────────

HUELLAS = [{0xA1}, {0xB2}, {0xC3}]


def _run_ok(llamadas):
    def run(args, **kwargs):
        llamadas.append(args)
        return subprocess.CompletedProcess(args=args, returncode=0, stdout="", stderr="")
    return run


def _huella(respuestas):
    """crc_wav falso: devuelve la siguiente (v1, v2) de la lista."""
    vistas = []

    def huella(wav, n, total):
        vistas.append((n, total))
        return respuestas[len(vistas) - 1]
    huella.vistas = vistas
    return huella


def test_con_huellas_lee_sin_paranoia_y_verifica():
    llamadas = []
    h = _huella([(0x999, 0xB2)])                 # coincide la v2
    r = ripear_pista("/dev/fake", 2, Path("/tmp/t.wav"), HUELLAS,
                     run=_run_ok(llamadas), desfase=6, huella=h)
    assert r == "verificada"
    assert llamadas == [["cdparanoia", "-Z", "-O", "6", "-d", "/dev/fake", "2", "/tmp/t.wav"]]
    assert h.vistas == [(2, 3)]


def test_huella_distinta_repite_con_paranoia():
    llamadas = []
    h = _huella([(1, 2), (3, 4)])                # ni la rápida ni la paranoica coinciden
    r = ripear_pista("/dev/fake", 1, Path("/tmp/t.wav"), HUELLAS,
                     run=_run_ok(llamadas), desfase=6, huella=h)
    assert r == "ok"
    assert "-Z" in llamadas[0] and "-X" in llamadas[1]
    assert all(a[1:4] != ["-Z"] for a in llamadas[1:])


def test_paranoia_que_coincide_es_verificada():
    llamadas = []
    h = _huella([(1, 2), (0xA1, 0)])
    r = ripear_pista("/dev/fake", 1, Path("/tmp/t.wav"), HUELLAS,
                     run=_run_ok(llamadas), desfase=6, huella=h)
    assert r == "verificada"
    assert len(llamadas) == 2


def test_lectura_rapida_fallida_pasa_a_paranoia():
    llamadas = []

    def run(args, **kwargs):
        llamadas.append(args)
        rc = 1 if "-Z" in args else 0
        return subprocess.CompletedProcess(args=args, returncode=rc, stdout="", stderr="")
    h = _huella([(0xB2, 0)])
    r = ripear_pista("/dev/fake", 2, Path("/tmp/t.wav"), HUELLAS, run=run, desfase=6, huella=h)
    assert r == "verificada" and len(llamadas) == 2 and "-X" in llamadas[1]


def test_sin_huellas_no_hay_lectura_rapida():
    llamadas = []
    r = ripear_pista("/dev/fake", 1, Path("/tmp/t.wav"), None,
                     run=_run_ok(llamadas), desfase=6, huella=_huella([]))
    assert r == "ok"
    assert llamadas == [["cdparanoia", "-X", "-O", "6", "-d", "/dev/fake", "1", "/tmp/t.wav"]]


def test_el_desfase_va_en_todas_las_lecturas():
    llamadas = []

    def run(args, **kwargs):
        llamadas.append(args)
        return subprocess.CompletedProcess(args=args, returncode=1, stdout="", stderr="")
    ripear_pista("/dev/fake", 1, Path("/tmp/t.wav"), HUELLAS, run=run, desfase=6,
                 huella=_huella([]))
    assert len(llamadas) == 3
    assert all(a[a.index("-O") + 1] == "6" for a in llamadas)


# ── Última pista: no leer más allá del final del disco ──────────────────────

import array as _array
import struct as _struct
import wave as _wave


def _escribir_wav(ruta, muestras):
    with _wave.open(str(ruta), "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(44100)
        w.writeframes(_array.array("I", muestras).tobytes())


def _leer_wav(ruta):
    with _wave.open(str(ruta), "rb") as w:
        a = _array.array("I")
        a.frombytes(w.readframes(w.getnframes()))
    return list(a)


def test_ultima_pista_se_lee_sin_desfase_y_se_desplaza(tmp_path):
    # Con desfase +6 la última pista pediría muestras del lead-out: el SE-208
    # se quedó 4 min golpeando (2026-11-28). Se lee sin -O y se desplaza en el
    # fichero, con silencio al final (lo que hace EAC sin «overread»).
    wav = tmp_path / "p.wav"
    llamadas = []

    def run(args, **kwargs):
        llamadas.append(args)
        _escribir_wav(wav, range(1, 11))
        return subprocess.CompletedProcess(args=args, returncode=0, stdout="", stderr="")

    r = ripear_pista("/dev/fake", 3, wav, None, run=run, desfase=2, total=3)
    assert r == "ok"
    assert all("-O" not in a for a in llamadas)
    assert _leer_wav(wav) == [3, 4, 5, 6, 7, 8, 9, 10, 0, 0]


def test_primera_pista_con_desfase_negativo_tampoco_lee_fuera(tmp_path):
    wav = tmp_path / "p.wav"

    def run(args, **kwargs):
        assert "-O" not in args
        _escribir_wav(wav, range(1, 6))
        return subprocess.CompletedProcess(args=args, returncode=0, stdout="", stderr="")

    ripear_pista("/dev/fake", 1, wav, None, run=run, desfase=-2, total=3)
    assert _leer_wav(wav) == [0, 0, 1, 2, 3]


def test_pista_intermedia_sigue_con_desfase(tmp_path):
    llamadas = []
    ripear_pista("/dev/fake", 2, tmp_path / "p.wav", None, run=_run_ok(llamadas),
                 desfase=6, total=3)
    assert llamadas[0][llamadas[0].index("-O") + 1] == "6"
