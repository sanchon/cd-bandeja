"""Tests de accuraterip.py (sin red ni unidad).

Los valores del disco de Sade («Lovers Rock», 11 pistas) son reales: su ID se
encontró en AccurateRip el 2026-11-28 y la huella de la pista 1 ripeada en
srv3 con desfase +6 coincidía con la base de datos.
"""

import array
import io
import struct
import urllib.error
import wave

import pytest

from cd_bandeja import accuraterip as ar

# TOC de python-discid: primera, última, lead-out y el inicio de cada pista.
SADE = ("1 11 199610 150 20770 41340 63315 85910 97957 117040 127437 "
        "145790 163002 182095")


def test_id_y_url_de_un_disco_real():
    nombre, url = ar.ids(SADE, 11)
    assert nombre == "dBAR-011-0012f5f8-00a1cd3a-930a630b"
    assert url == ("http://www.accuraterip.com/accuraterip/8/f/5/"
                   "dBAR-011-0012f5f8-00a1cd3a-930a630b.bin")


def test_id_cd_extra_cuenta_solo_las_de_audio():
    # 12 pistas en la TOC y la última es de datos: AccurateRip usa 11 pistas y
    # el lead-out de audio = inicio de la pista de datos - 11400; el CDDB, todas.
    toc = ("1 12 316549 150 23640 44204 68051 90562 117433 150757 181683 "
           "207755 234733 262170 294010")
    nombre, _ = ar.ids(toc, 11)
    assert nombre == "dBAR-011-00195bfc-00dec379-9b107a0c"


def _bloque(id13, pistas):
    return id13 + b"".join(struct.pack("<BII", conf, crc, 0) for conf, crc in pistas)


def test_parsear_junta_los_envios_e_ignora_ceros():
    id13 = bytes(13)
    datos = (_bloque(id13, [(5, 0xAAAA), (3, 0xBBBB)])
             + _bloque(id13, [(2, 0xCCCC), (0, 0xDDDD)])     # confianza 0: no cuenta
             + _bloque(id13, [(1, 0), (4, 0xBBBB)]))          # CRC 0: no cuenta
    assert ar.parsear(datos, 2) == [{0xAAAA, 0xCCCC}, {0xBBBB}]


def test_parsear_vacio_es_none():
    assert ar.parsear(b"", 2) is None
    assert ar.parsear(_bloque(bytes(13), [(0, 1), (0, 2)]), 2) is None


def test_crc_pista_central_sin_recortes():
    m = array.array("I", [1, 2, 3])
    assert ar.crc(m, 2, 3) == (14, 14)          # 1·1 + 2·2 + 3·3


def test_crc_v2_suma_la_parte_alta():
    m = array.array("I", [0xFFFFFFFF, 0xFFFFFFFF])
    # posición 1: 0xFFFFFFFF; posición 2: 0x1_FFFFFFFE
    v1, v2 = ar.crc(m, 2, 3)
    assert v1 == (0xFFFFFFFF + 0x1FFFFFFFE) & 0xFFFFFFFF
    assert v2 == (0xFFFFFFFF + 0xFFFFFFFE + 0x1) & 0xFFFFFFFF


def test_crc_primera_y_ultima_recortan_cinco_sectores():
    n = 10000
    m = array.array("I", [1] * n)
    # primera: posiciones 2940..n; última: 1..n-2940; única: 2940..n-2940
    assert ar.crc(m, 1, 3)[0] == sum(range(2940, n + 1))
    assert ar.crc(m, 3, 3)[0] == sum(range(1, n - 2940 + 1))
    assert ar.crc(m, 1, 1)[0] == sum(range(2940, n - 2940 + 1))


def test_crc_wav_lee_las_muestras(tmp_path):
    wav = tmp_path / "p.wav"
    with wave.open(str(wav), "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(44100)
        w.writeframes(struct.pack("<hhhh", 1, 0, 2, 0))   # muestras 1 y 2
    assert ar.crc_wav(wav, 2, 3) == (1 + 4, 1 + 4)


def test_consultar_baja_y_parsea():
    datos = _bloque(bytes(13), [(7, 0x1234)] * 11)
    pedidas = []

    def abrir(req, timeout=None):
        pedidas.append(req.full_url)
        return io.BytesIO(datos)

    assert ar.consultar(SADE, 11, abrir=abrir) == [{0x1234}] * 11
    assert pedidas[0].endswith("dBAR-011-0012f5f8-00a1cd3a-930a630b.bin")


@pytest.mark.parametrize("fallo", [
    urllib.error.HTTPError("u", 404, "Not Found", {}, None),
    urllib.error.URLError("sin red"),
    TimeoutError(),
])
def test_consultar_sin_datos_o_sin_red_es_none(fallo):
    # Sin AccurateRip se lee como siempre (paranoia completa): no es un error.
    def abrir(req, timeout=None):
        raise fallo

    assert ar.consultar(SADE, 11, abrir=abrir) is None
