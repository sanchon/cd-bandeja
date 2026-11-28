"""Tests de shazam.py: reconocer un CD que MusicBrainz no conoce (sin red)."""

import json
from pathlib import Path

from cd_bandeja import shazam

FIX = Path(__file__).parent / "fixtures"
LOVE_DELUXE = json.loads((FIX / "release_love_deluxe.json").read_text(encoding="utf-8"))
DURACIONES = [t["length"] / 1000 for t in LOVE_DELUXE["media"][0]["tracks"]]


def _oido(titulo, artista="Sade", album="Love Deluxe"):
    return {"titulo": titulo, "artista": artista, "album": album}


def test_interpretar_resultado_real():
    r = json.loads((FIX / "shazam_pearls.json").read_text(encoding="utf-8"))
    assert shazam.interpretar(r) == _oido("Pearls")
    assert shazam.interpretar({}) is None
    assert shazam.interpretar({"matches": []}) is None


def test_candidatos_por_votos():
    assert shazam.candidatos([_oido("No Ordinary Love"),
                              _oido("Feel No Pain", album="Love Deluxe (Remastered)"),
                              _oido("X", album="Otro"), None]) == \
        [("Sade", "Love Deluxe"), ("Sade", "Otro")]
    assert shazam.candidatos([_oido("A", album="")] * 3) == []
    assert shazam.candidatos([None]) == []


def test_recopilatorio_aunque_shazam_de_el_album_original():
    # 2026-11-28, «The Best of Sade»: Shazam dio «Diamond Life» para las dos
    # primeras y el recopilatorio para la tercera. Manda la TOC.
    diamond = json.loads(json.dumps(LOVE_DELUXE))
    diamond["id"] = "diamond"
    diamond["media"][0]["tracks"] = diamond["media"][0]["tracks"][:8]
    ediciones = {"diamond": diamond, LOVE_DELUXE["id"]: LOVE_DELUXE}
    buscadas = []

    def buscar(artista, titulo):
        buscadas.append(titulo)
        return ["diamond"] if titulo == "Diamond Life" else [LOVE_DELUXE["id"]]

    oidos = [_oido("Your Love Is King", album="Diamond Life"),
             _oido("Hang On to Your Love", album="Diamond Life"),
             _oido("Smooth Operator", album="Love Deluxe")]
    a = shazam.album_por_shazam(oidos, DURACIONES, buscar, ediciones.get)
    assert buscadas == ["Diamond Life", "Love Deluxe"]
    assert a.release_id == LOVE_DELUXE["id"]


def test_album_por_shazam_elige_la_edicion_que_cuadra_con_la_toc():
    otra = json.loads(json.dumps(LOVE_DELUXE))
    otra["id"] = "otra"
    otra["media"][0]["tracks"] = otra["media"][0]["tracks"][:8]     # 8 pistas: no cuadra
    ediciones = {"otra": otra, LOVE_DELUXE["id"]: LOVE_DELUXE}
    pedidas = []

    def buscar(artista, titulo):
        pedidas.append((artista, titulo))
        return ["otra", LOVE_DELUXE["id"]]

    oidos = [_oido("No Ordinary Love"), _oido("Feel No Pain"), _oido("I Couldn't Love You More")]
    a = shazam.album_por_shazam(oidos, DURACIONES, buscar, ediciones.get)
    assert pedidas == [("Sade", "Love Deluxe")]
    assert (a.artista, a.titulo, a.release_id, len(a.pistas)) == \
        ("Sade", "Love Deluxe", LOVE_DELUXE["id"], 9)
    assert a.pistas[6].titulo == "Pearls"


def test_album_por_shazam_sin_coincidencia_o_con_fallos_es_none():
    oidos = [_oido("A"), _oido("B")]
    assert shazam.album_por_shazam(oidos, DURACIONES, lambda a, t: [], lambda i: None) is None
    assert shazam.album_por_shazam([None, None], DURACIONES, lambda a, t: ["x"],
                                   lambda i: LOVE_DELUXE) is None
    corta = DURACIONES[:8]                       # una sola edición y no cuadra
    assert shazam.album_por_shazam(oidos, corta, lambda a, t: ["x"],
                                   lambda i: LOVE_DELUXE) is None

    def caido(*a):
        raise OSError("503")
    assert shazam.album_por_shazam(oidos, DURACIONES, caido, lambda i: None) is None
    assert shazam.album_por_shazam(oidos, DURACIONES, lambda a, t: ["x"], caido) is None


def test_reconocer_fallo_de_shazam_es_none(tmp_path):
    wav = tmp_path / "f.wav"
    wav.write_bytes(b"RIFF")

    async def roto(datos):
        raise RuntimeError("429")

    async def bien(datos):
        assert datos == b"RIFF"
        return json.loads((FIX / "shazam_pearls.json").read_text(encoding="utf-8"))

    assert shazam.reconocer(wav, reconocedor=roto) is None
    assert shazam.reconocer(wav, reconocedor=bien) == _oido("Pearls")


def test_recortar_un_trozo_del_wav(tmp_path):
    import struct
    import wave
    wav, trozo = tmp_path / "p.wav", tmp_path / "t.wav"
    with wave.open(str(wav), "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(100)                       # 100 muestras por segundo
        w.writeframes(b"".join(struct.pack("<hh", i, 0) for i in range(6000)))
    shazam.recortar(wav, trozo, desde=30, segundos=12)
    with wave.open(str(trozo), "rb") as w:
        assert w.getnframes() == 1200
        assert struct.unpack("<hh", w.readframes(1)) == (3000, 0)
    shazam.recortar(wav, trozo, desde=55, segundos=12)    # corta: desde el principio
    with wave.open(str(trozo), "rb") as w:
        assert struct.unpack("<hh", w.readframes(1)) == (0, 0)
