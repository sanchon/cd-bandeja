"""Tests para el módulo musicbrainz.py: Pista, Album, album_desde_discid,
album_desconocido.

Fixtures
--------
- ``discid_un_disco.json``: respuesta de MusicBrainz para el disc ID
  ``.MaqDLotP30XHeibu5Neig4bQNg-`` (Abbey Road, The Beatles, edición
  japonesa de 1998). Obtenido con::

    curl -A "cd-bandeja/1.0 (homelab)" \
      "https://musicbrainz.org/ws/2/discid/.MaqDLotP30XHeibu5Neig4bQNg-?inc=artist-credits+recordings+release-groups&fmt=json"

  El disc ID se encontró consultando la edición
  ``fc48d851-5dd4-3080-9f7f-a57bbe5c4c61`` (Abbey Road, 1998-03-11, JP) con::

    curl -A "cd-bandeja/1.0 (homelab)" \
      "https://musicbrainz.org/ws/2/release/fc48d851-5dd4-3080-9f7f-a57bbe5c4c61?inc=discids+recordings+artist-credits+release-groups&fmt=json"

- ``discid_doble_disco.json``: respuesta para el disc ID
  ``uDAm7lKUREWYqiy5SA5BJ.OI6QM-`` (disco 2 de The Wall, Pink Floyd,
  edición de 1994). Obtenido con::

    curl -A "cd-bandeja/1.0 (homelab)" \
      "https://musicbrainz.org/ws/2/discid/uDAm7lKUREWYqiy5SA5BJ.OI6QM-?inc=artist-credits+recordings+release-groups&fmt=json"

  El disc ID se encontró consultando la edición
  ``b13b64f6-85fc-3c1c-8aae-e5adb94d7181`` (The Wall, 1994-10-10) con::

    curl -A "cd-bandeja/1.0 (homelab)" \
      "https://musicbrainz.org/ws/2/release/b13b64f6-85fc-3c1c-8aae-e5adb94d7181?inc=discids+recordings+artist-credits+release-groups&fmt=json"
"""

import copy
import json
from datetime import datetime
from pathlib import Path

import pytest

from cd_bandeja.musicbrainz import (
    Album,
    Pista,
    album_desconocido,
    album_desde_discid,
)

# ── Rutas a los fixtures ────────────────────────────────────────────────────

FIXTURES = Path(__file__).parent / "fixtures"


def _cargar_fixture(nombre: str) -> dict:
    """Carga un fixture JSON y devuelve el dict parseado."""
    with open(FIXTURES / nombre, "r", encoding="utf-8") as fh:
        return json.load(fh)


# ── Tests ────────────────────────────────────────────────────────────────────

def test_un_disco():
    """El álbum se extrae correctamente del fixture de un solo disco."""
    resp = _cargar_fixture("discid_un_disco.json")
    disc_id = resp["id"]  # ".MaqDLotP30XHeibu5Neig4bQNg-"

    album = album_desde_discid(resp, disc_id)

    # La primera edición con portada del fixture es la británica de 1987
    assert album is not None
    assert album.artista == "The Beatles"
    assert album.titulo == "Abbey Road"
    # Año: primeros 4 caracteres de "date"
    assert album.anio == "1987"
    # Un solo disco
    assert album.medio == 1
    assert album.medios_total == 1
    # 17 pistas
    assert len(album.pistas) == 17
    # Primera pista
    assert album.pistas[0].numero == 1
    assert album.pistas[0].titulo == "Come Together"
    assert album.pistas[0].artista == "The Beatles"
    # IDs de MusicBrainz
    assert album.release_id is not None
    assert album.artista_id is not None
    assert album.release_group_id is not None
    assert album.pistas[0].recording_id is not None


def test_doble_disco_2():
    """El disco 2 de un álbum doble tiene medio==2 y medios_total==2."""
    resp = _cargar_fixture("discid_doble_disco.json")
    disc_id = resp["id"]  # "uDAm7lKUREWYqiy5SA5BJ.OI6QM-"

    album = album_desde_discid(resp, disc_id)

    assert album is not None
    assert album.medio == 2
    assert album.medios_total == 2
    # Debe tener pistas
    assert len(album.pistas) == 13  # The Wall disco 2 tiene 13 pistas


def test_prefiere_edicion_con_portada():
    """Si solo la segunda edición tiene portada, se elige esa."""
    resp = _cargar_fixture("discid_un_disco.json")
    disc_id = resp["id"]

    # Modificar el fixture: la primera edición no tiene portada,
    # la segunda sí. Dejamos las demás igual.
    resp_mod = copy.deepcopy(resp)
    # Hay al menos 2 releases; ponemos front=False a la primera
    resp_mod["releases"][0]["cover-art-archive"]["front"] = False
    # La segunda ya tiene front=True (verificamos)
    assert resp_mod["releases"][1]["cover-art-archive"]["front"] is True

    album = album_desde_discid(resp_mod, disc_id)

    # Debe elegir la segunda edición (fc48d851..., japonesa de 1998)
    assert album is not None
    assert album.release_id == resp_mod["releases"][1]["id"]
    # Verificamos que es la edición japonesa (date=1998-03-11)
    assert album.anio == "1998"


def test_desconocido_sin_cdtext():
    """Un CD sin identificar y sin CD-Text produce el álbum genérico."""
    cuando = datetime(2026, 11, 27, 18, 40, 0)
    album = album_desconocido(n_pistas=5, cuando=cuando, cdtext=None)

    assert album.artista == "CD desconocido"
    assert album.titulo == "CD desconocido (2026-11-27 18:40)"
    assert album.anio is None
    assert album.medio == 1
    assert album.medios_total == 1
    assert album.release_id is None
    assert album.artista_id is None
    assert album.release_group_id is None
    assert len(album.pistas) == 5
    assert album.pistas[0].numero == 1
    assert album.pistas[0].titulo == "Pista 01"
    assert album.pistas[0].artista == "CD desconocido"
    assert album.pistas[0].recording_id is None
    assert album.pistas[4].numero == 5
    assert album.pistas[4].titulo == "Pista 05"


def test_desconocido_con_cdtext():
    """Un CD sin identificar pero con CD-Text usa los títulos del CD-Text."""
    cuando = datetime(2026, 11, 27, 19, 0, 0)
    cdtext = {
        "artista": "Artista CD-Text",
        "titulo": "Álbum CD-Text",
        "pistas": {
            1: "Primera canción",
            2: "Segunda canción",
            3: "Tercera canción",
        },
    }

    album = album_desconocido(n_pistas=3, cuando=cuando, cdtext=cdtext)

    assert album.artista == "Artista CD-Text"
    assert album.titulo == "Álbum CD-Text"
    assert album.anio is None
    assert len(album.pistas) == 3
    assert album.pistas[0].titulo == "Primera canción"
    assert album.pistas[0].artista == "Artista CD-Text"
    assert album.pistas[1].titulo == "Segunda canción"
    assert album.pistas[2].titulo == "Tercera canción"


def test_desconocido_cdtext_sin_artista_ni_titulo():
    """CD-Text que solo tiene pistas: artista y título genéricos."""
    cuando = datetime(2026, 12, 1, 10, 0, 0)
    cdtext = {
        "pistas": {
            1: "Track One",
            2: "Track Two",
        }
    }

    album = album_desconocido(n_pistas=2, cuando=cuando, cdtext=cdtext)

    assert album.artista == "CD desconocido"
    assert album.titulo == "CD desconocido (2026-12-01 10:00)"
    assert album.pistas[0].titulo == "Track One"
    assert album.pistas[0].artista == "CD desconocido"


def test_album_desde_discid_sin_releases():
    """Un discid sin releases devuelve None."""
    resp = {
        "id": "fake_disc_id",
        "offsets": [150, 10000],
        "sectors": 50000,
        "releases": [],
    }
    assert album_desde_discid(resp, "fake_disc_id") is None


def test_album_desde_discid_discid_no_encontrado_en_medios():
    """Un discid que no está en los discos de ningún medio devuelve None."""
    resp = _cargar_fixture("discid_un_disco.json")
    # Usamos un disc_id que no está en la respuesta
    assert album_desde_discid(resp, "disc_id_inexistente") is None


# --- Casos añadidos en la revisión (Claude) ----------------------------------

DOBLE = "uDAm7lKUREWYqiy5SA5BJ.OI6QM-"


def _con_disco(release: dict) -> bool:
    return any(d.get("id") == DOBLE for m in release["media"] for d in m.get("discs", []))


def test_elige_solo_entre_ediciones_que_tienen_el_disco():
    resp = copy.deepcopy(_cargar_fixture("discid_doble_disco.json"))
    ajena = copy.deepcopy(resp["releases"][0])
    for m in ajena["media"]:
        m["discs"] = []
    ajena["title"] = "Edición ajena"
    resp["releases"].insert(0, ajena)
    album = album_desde_discid(resp, DOBLE)
    assert album is not None and album.titulo != "Edición ajena"


def test_prefiere_menos_discos_que_una_caja():
    resp = copy.deepcopy(_cargar_fixture("discid_doble_disco.json"))
    caja = next(r for r in resp["releases"] if len(r["media"]) > 2 and _con_disco(r))
    resp["releases"].remove(caja)
    resp["releases"].insert(0, caja)
    album = album_desde_discid(resp, DOBLE)
    assert album.medios_total == 2 and album.titulo == "The Wall"


def test_medios_total_cuenta_solo_cd():
    resp = copy.deepcopy(_cargar_fixture("discid_doble_disco.json"))
    r = next(r for r in resp["releases"] if r["title"] == "The Wall" and _con_disco(r))
    resp["releases"] = [r]
    r["media"].append({"format": "DVD-Video", "position": 3, "discs": [], "tracks": []})
    assert album_desde_discid(resp, DOBLE).medios_total == 2


def test_numero_de_pista_por_posicion():
    resp = copy.deepcopy(_cargar_fixture("discid_doble_disco.json"))
    r = next(r for r in resp["releases"] if r["title"] == "The Wall" and _con_disco(r))
    resp["releases"] = [r]
    for m in r["media"]:
        for i, t in enumerate(m["tracks"], 1):
            t["number"] = f"B{i}"
    album = album_desde_discid(resp, DOBLE)
    assert [p.numero for p in album.pistas][:3] == [1, 2, 3]


def test_consultar_error_de_red_lanza(monkeypatch):
    # Un fallo de red no es «disco desconocido»: si devolviera None, el CD se
    # quedaría para siempre como desconocido aunque MusicBrainz lo conozca.
    import urllib.error
    import cd_bandeja.musicbrainz as mb

    def sin_red(*a, **k):
        raise urllib.error.URLError("sin red")

    monkeypatch.setattr(mb.urllib.request, "urlopen", sin_red)
    monkeypatch.setattr(mb, "_esperar_tasa", lambda: None)
    with pytest.raises(OSError):
        mb.consultar_discid("x", "1+1+100+150")


def test_numero_de_disco_entre_los_cd():
    # CD+DVD con el DVD primero: el CD es el disco 1 de 1, no el 2.
    resp = copy.deepcopy(_cargar_fixture("discid_un_disco.json"))
    r = resp["releases"][0]
    resp["releases"] = [r]
    m = next(m for m in r["media"] if any(d["id"] == ".MaqDLotP30XHeibu5Neig4bQNg-" for d in m.get("discs", [])))
    r["media"] = [{"format": "DVD-Video", "position": 1, "discs": [], "tracks": []}, m]
    m["position"] = 2
    a = album_desde_discid(resp, ".MaqDLotP30XHeibu5Neig4bQNg-")
    assert (a.medio, a.medios_total) == (1, 1)


def test_prefiere_edicion_ya_en_la_bandeja():
    resp = copy.deepcopy(_cargar_fixture("discid_doble_disco.json"))
    candidatas = [r for r in resp["releases"] if _con_disco(r) and len(r["media"]) == 2]
    assert len(candidatas) >= 2
    preferida = candidatas[-1]["id"]
    assert album_desde_discid(resp, DOBLE).release_id != preferida
    assert album_desde_discid(resp, DOBLE, preferidas={preferida}).release_id == preferida


def test_consultar_toc_con_espacios_va_con_mas(monkeypatch):
    # python-discid da toc_string separado por espacios; en la URL van «+».
    # Con espacios urllib lanza InvalidURL y el CD real fallaba (2026-11-28).
    import io
    import json as _json
    import cd_bandeja.musicbrainz as mb

    vistas = []

    def falso(req, timeout=None):
        vistas.append(req.full_url)
        return io.BytesIO(_json.dumps({"releases": [{"id": "r"}]}).encode())

    monkeypatch.setattr(mb.urllib.request, "urlopen", falso)
    monkeypatch.setattr(mb, "_esperar_tasa", lambda: None)
    mb.consultar_discid("x", "1 12 316549 150 23640")
    assert "toc=1+12+316549+150+23640&" in vistas[0]
    assert " " not in vistas[0]


# --- Edición por duraciones (CD identificado por Shazam) ---------------------

LOVE_DELUXE = _cargar_fixture("release_love_deluxe.json")
DUR_LD = [t["length"] / 1000 for t in LOVE_DELUXE["media"][0]["tracks"]]


def test_album_desde_release_si_las_duraciones_cuadran():
    from cd_bandeja.musicbrainz import album_desde_release
    a = album_desde_release(LOVE_DELUXE, [d + 1.5 for d in DUR_LD])     # ±3 s de margen
    assert (a.titulo, a.medio, a.medios_total, len(a.pistas)) == ("Love Deluxe", 1, 1, 9)
    assert a.release_group_id == LOVE_DELUXE["release-group"]["id"]


def test_album_desde_release_que_no_cuadra_es_none():
    from cd_bandeja.musicbrainz import album_desde_release
    otra = list(DUR_LD)
    otra[4] += 10
    assert album_desde_release(LOVE_DELUXE, otra) is None
    assert album_desde_release(LOVE_DELUXE, DUR_LD[:8]) is None


def test_buscar_ediciones_solo_cd_oficiales(monkeypatch):
    import io
    import json as _json
    import cd_bandeja.musicbrainz as mb

    datos = _cargar_fixture("busqueda_love_deluxe.json")
    vistas = []

    def falso(req, timeout=None):
        vistas.append(req.full_url)
        return io.BytesIO(_json.dumps(datos).encode())

    monkeypatch.setattr(mb.urllib.request, "urlopen", falso)
    monkeypatch.setattr(mb, "_esperar_tasa", lambda: None)
    ids = mb.buscar_ediciones("Sade", "Love Deluxe")
    esperado = [r["id"] for r in datos["releases"]
                if r.get("status") == "Official"
                and any("CD" in (m.get("format") or "") for m in r.get("media", []))]
    assert ids == esperado and ids[0] == LOVE_DELUXE["id"]
    assert " " not in vistas[0] and "release%3A%22Love+Deluxe%22" in vistas[0]


def test_503_se_reintenta(monkeypatch):
    # MusicBrainz da 503 a menudo cuando va cargado (2026-11-28, varias veces).
    import io
    import json as _json
    import urllib.error
    import cd_bandeja.musicbrainz as mb

    respuestas = [urllib.error.HTTPError("u", 503, "busy", {}, None),
                  urllib.error.HTTPError("u", 503, "busy", {}, None),
                  io.BytesIO(_json.dumps({"id": "r"}).encode())]

    def falso(req, timeout=None):
        r = respuestas.pop(0)
        if isinstance(r, Exception):
            raise r
        return r

    monkeypatch.setattr(mb.urllib.request, "urlopen", falso)
    monkeypatch.setattr(mb, "_esperar_tasa", lambda: None)
    monkeypatch.setattr(mb.time, "sleep", lambda s: None)
    assert mb.edicion("r") == {"id": "r"}

    respuestas[:] = [urllib.error.HTTPError("u", 503, "busy", {}, None)] * 4
    with pytest.raises(urllib.error.HTTPError):
        mb.edicion("r")
