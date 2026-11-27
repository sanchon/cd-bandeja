"""Tests para el módulo estado.py: Estado, cargar, guardar, buscar_por_discid,
entrada y completo."""

import json
from datetime import datetime
from pathlib import Path

import pytest

from cd_bandeja.estado import (
    Estado,
    buscar_por_discid,
    cargar,
    completo,
    entrada,
    guardar,
)


# --- Fixtures de ayuda -------------------------------------------------------

def _estado_ejemplo(
    *,
    identificado: bool = True,
    medios_total: int = 1,
    discos: dict | None = None,
    copiado: str | None = None,
) -> Estado:
    """Fabrica un Estado con valores por defecto razonables."""
    if discos is None:
        discos = {
            "disc_default": {
                "medio": 1,
                "pistas_total": 3,
                "hechas": [1, 2, 3],
                "con_errores": [],
                "entrada": "2026-11-27T18:40:00",
            }
        }
    return Estado(
        album={
            "artista": "Artista de prueba",
            "titulo": "Álbum de prueba",
            "anio": "2026",
            "release_id": "rel-1",
            "artista_id": "art-1",
            "release_group_id": "rg-1",
            "medio": 1,
            "medios_total": medios_total,
            "pistas": [],
        },
        identificado=identificado,
        medios_total=medios_total,
        discos=discos,
        copiado=copiado,
    )


# --- Tests -------------------------------------------------------------------

def test_guardar_cargar_ida_y_vuelta(tmp_path: Path):
    """Un Estado guardado y recargado es igual al original."""
    original = _estado_ejemplo(
        identificado=True,
        medios_total=2,
        discos={
            "abc123": {
                "medio": 1,
                "pistas_total": 10,
                "hechas": [1, 2, 3],
                "con_errores": [],
                "entrada": "2026-11-27T18:40:00",
            },
            "def456": {
                "medio": 2,
                "pistas_total": 12,
                "hechas": [1, 2, 3, 4, 5],
                "con_errores": [6],
                "entrada": "2026-11-28T09:15:00",
            },
        },
        copiado="2026-11-29T01:00:00",
    )

    guardar(tmp_path, original)
    cargado = cargar(tmp_path)

    assert cargado == original
    # Verificar que el fichero existe en la ruta esperada
    assert (tmp_path / ".cd-bandeja.json").exists()


def test_guardar_es_atomico(tmp_path: Path):
    """El guardado no deja temporales y escribe el fichero de una vez."""
    original = _estado_ejemplo()

    guardar(tmp_path, original)

    # Solo debe existir .cd-bandeja.json, ningún temporal
    contenidos = list(tmp_path.iterdir())
    assert len(contenidos) == 1
    assert contenidos[0].name == ".cd-bandeja.json"


def test_cargar_archivo_inexistente(tmp_path: Path):
    """Cargar desde una carpeta sin .cd-bandeja.json lanza FileNotFoundError."""
    with pytest.raises(FileNotFoundError):
        cargar(tmp_path)


def test_buscar_por_discid_encuentra_desconocido(tmp_path: Path):
    """Encuentra la carpeta de un CD desconocido por su disc_id."""
    raiz = tmp_path / "raiz"
    raiz.mkdir()

    dir_album = raiz / "CD desconocido" / "CD desconocido (2026-11-27 18:40)"
    dir_album.mkdir(parents=True)

    disc_id = "some_disc_id_123"
    e = _estado_ejemplo(
        identificado=False,
        medios_total=1,
        discos={
            disc_id: {
                "medio": 1,
                "pistas_total": 5,
                "hechas": [],
                "con_errores": [],
                "entrada": "2026-11-27T18:40:00",
            }
        },
    )
    e.album = {
        "artista": "CD desconocido",
        "titulo": "CD desconocido (2026-11-27 18:40)",
        "anio": None,
        "release_id": None,
        "artista_id": None,
        "release_group_id": None,
        "medio": 1,
        "medios_total": 1,
        "pistas": [],
    }
    guardar(dir_album, e)

    # Se encuentra por su disc_id
    encontrado = buscar_por_discid(raiz, disc_id)
    assert encontrado == dir_album

    # Un disc_id distinto da None
    assert buscar_por_discid(raiz, "different_disc_id") is None


def test_buscar_por_discid_raiz_sin_albumes(tmp_path: Path):
    """Una raíz vacía devuelve None."""
    raiz = tmp_path / "vacia"
    raiz.mkdir()
    assert buscar_por_discid(raiz, "cualquiera") is None


def test_entrada_es_la_mas_reciente():
    """La entrada del álbum es la fecha más reciente entre sus discos."""
    e = Estado(
        album={},
        identificado=True,
        medios_total=2,
        discos={
            "disc1": {
                "medio": 1,
                "pistas_total": 5,
                "hechas": [],
                "con_errores": [],
                "entrada": "2026-11-20T10:00:00",
            },
            "disc2": {
                "medio": 2,
                "pistas_total": 5,
                "hechas": [],
                "con_errores": [],
                "entrada": "2026-11-25T10:00:00",
            },
        },
        copiado=None,
    )

    assert entrada(e) == datetime(2026, 11, 25, 10, 0, 0)


def test_entrada_un_solo_disco():
    """Con un solo disco, entrada devuelve su fecha."""
    e = Estado(
        album={},
        identificado=True,
        medios_total=1,
        discos={
            "only": {
                "medio": 1,
                "pistas_total": 8,
                "hechas": [1, 2],
                "con_errores": [],
                "entrada": "2026-12-01T12:00:00",
            }
        },
        copiado=None,
    )
    assert entrada(e) == datetime(2026, 12, 1, 12, 0, 0)


def test_completo_falso_si_falta_disco():
    """Un álbum de 2 discos no está completo si solo hay 1."""
    e = _estado_ejemplo(
        medios_total=2,
        discos={
            "disc1": {
                "medio": 1,
                "pistas_total": 3,
                "hechas": [1, 2, 3],
                "con_errores": [],
                "entrada": "2026-11-27T18:40:00",
            }
            # Falta el disco 2
        },
    )
    assert not completo(e)


def test_completo_falso_si_con_errores():
    """Un álbum con una pista en con_errores no está completo."""
    e = _estado_ejemplo(
        discos={
            "disc1": {
                "medio": 1,
                "pistas_total": 3,
                "hechas": [1, 2, 3],
                "con_errores": [2],
                "entrada": "2026-11-27T18:40:00",
            }
        }
    )
    assert not completo(e)


def test_completo_falso_si_no_identificado():
    """Un CD desconocido no está completo (identificado=False)."""
    e = _estado_ejemplo(identificado=False)
    assert not completo(e)


def test_completo_verdadero_un_disco():
    """Un álbum de un solo disco con todas las pistas hechas está completo."""
    e = _estado_ejemplo(
        medios_total=1,
        discos={
            "disc1": {
                "medio": 1,
                "pistas_total": 3,
                "hechas": [1, 2, 3],
                "con_errores": [],
                "entrada": "2026-11-27T18:40:00",
            }
        },
    )
    assert completo(e)


def test_completo_verdadero_dos_discos():
    """Un álbum de dos discos con todo hecho está completo."""
    e = _estado_ejemplo(
        medios_total=2,
        discos={
            "disc1": {
                "medio": 1,
                "pistas_total": 3,
                "hechas": [1, 2, 3],
                "con_errores": [],
                "entrada": "2026-11-27T18:40:00",
            },
            "disc2": {
                "medio": 2,
                "pistas_total": 4,
                "hechas": [1, 2, 3, 4],
                "con_errores": [],
                "entrada": "2026-11-27T18:40:00",
            },
        },
    )
    assert completo(e)


def test_completo_falso_si_faltan_pistas():
    """Un álbum con pistas sin ripear no está completo."""
    e = _estado_ejemplo(
        discos={
            "disc1": {
                "medio": 1,
                "pistas_total": 5,
                "hechas": [1, 2],  # faltan 3, 4, 5
                "con_errores": [],
                "entrada": "2026-11-27T18:40:00",
            }
        }
    )
    assert not completo(e)
