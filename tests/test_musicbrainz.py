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
