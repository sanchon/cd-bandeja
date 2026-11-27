"""Tests para el módulo codificar.py: codificar un WAV a ALAC con etiquetas
y portada incrustada, usando ffmpeg y mutagen.

El test principal genera 1 s de silencio con ffmpeg, lo codifica con
``codificar()`` y comprueba con mutagen que el .m4a resultante tiene el
códec esperado, las etiquetas correctas, la portada y los MBIDs.
"""

import subprocess
from pathlib import Path

import pytest

from cd_bandeja.codificar import codificar
from cd_bandeja.musicbrainz import Album, Pista


# ── Helpers ──────────────────────────────────────────────────────────────────

def _generar_silencio(destino: Path, duracion: float = 1.0) -> None:
    """Genera un fichero WAV con silencio usando ffmpeg."""
    subprocess.run(
        [
            "ffmpeg", "-y",
            "-f", "lavfi", "-i", f"anullsrc=r=44100:cl=mono",
            "-t", str(duracion),
            str(destino),
        ],
        check=True, capture_output=True,
    )


def _generar_portada_jpeg(destino: Path) -> None:
    """Genera una imagen JPEG mínima válida (8×8 píxeles rojos) con ffmpeg."""
    subprocess.run(
        [
            "ffmpeg", "-y",
            "-f", "lavfi", "-i", "color=c=red:s=8x8",
            "-frames:v", "1",
            str(destino),
        ],
        check=True, capture_output=True,
    )


# ── Album y Pista de ejemplo ─────────────────────────────────────────────────

@pytest.fixture
def album_ejemplo() -> Album:
    """Un álbum de ejemplo con 3 pistas y MBIDs."""
    pistas = [
        Pista(numero=1, titulo="Come Together", artista="The Beatles",
              recording_id="a1b2c3d4-0001-4000-8000-000000000001"),
        Pista(numero=2, titulo="Something", artista="The Beatles",
              recording_id="a1b2c3d4-0002-4000-8000-000000000002"),
        Pista(numero=3, titulo="Maxwell's Silver Hammer", artista="The Beatles",
              recording_id="a1b2c3d4-0003-4000-8000-000000000003"),
    ]
    return Album(
        artista="The Beatles",
        titulo="Abbey Road",
        anio="1969",
        release_id="a1b2c3d4-5678-4000-8000-0000000000ab",
        artista_id="a1b2c3d4-9abc-4000-8000-0000000000cd",
        release_group_id="a1b2c3d4-def0-4000-8000-0000000000ef",
        medio=1,
        medios_total=1,
        pistas=pistas,
    )


@pytest.fixture
def album_sin_ids() -> Album:
    """Un álbum sin MBIDs (CD desconocido)."""
    pistas = [
        Pista(numero=1, titulo="Pista 01", artista="CD desconocido",
              recording_id=None),
    ]
    return Album(
        artista="CD desconocido",
        titulo="CD desconocido (2026-11-27 18:40)",
        anio=None,
        release_id=None,
        artista_id=None,
        release_group_id=None,
        medio=1,
        medios_total=1,
        pistas=pistas,
    )


# ── Test principal ───────────────────────────────────────────────────────────

def test_codificar_y_etiquetas(tmp_path: Path, album_ejemplo: Album):
    """Genera 1 s de silencio, lo codifica con codificar() y verifica
    que el .m4a resultante tiene códec ALAC, las etiquetas esperadas,
    la portada y los MBIDs.  Al terminar, .trabajo/ queda vacío.
    """
    # Simulamos la estructura de destino:
    #   raiz/<Artista>/<Álbum>/01 Come Together.m4a
    raiz = tmp_path / "cd-bandeja"
    dir_album = raiz / "The Beatles" / "Abbey Road"
    dir_album.mkdir(parents=True)
    destino = dir_album / "01 Come Together.m4a"

    # Generar WAV de entrada (en una carpeta temporal cualquiera)
    wav = tmp_path / "entrada.wav"
    _generar_silencio(wav, duracion=1.0)

    # Generar portada JPEG mínima
    portada_jpg = tmp_path / "portada.jpg"
    _generar_portada_jpeg(portada_jpg)
    portada_bytes = portada_jpg.read_bytes()

    pista = album_ejemplo.pistas[0]

    # ── Codificar ────────────────────────────────────────────────────────
    codificar(wav=wav, destino=destino, album=album_ejemplo, pista=pista,
              portada=portada_bytes)

    # ── Verificar que .trabajo/ está vacío ───────────────────────────────
    trabajo = raiz / ".trabajo"
    # Si la carpeta existe, debe estar vacía; si no existe también es válido
    if trabajo.exists():
        contenidos = list(trabajo.iterdir())
        assert contenidos == [], f".trabajo/ no está vacío: {contenidos}"

    # ── Verificar que el .m4a existe ─────────────────────────────────────
    assert destino.exists(), f"El fichero de destino no existe: {destino}"

    # ── Leer con mutagen ─────────────────────────────────────────────────
    from mutagen.mp4 import MP4, MP4Cover

    mp4 = MP4(str(destino))

    # Códec ALAC
    assert mp4.info.codec == "alac", f"Códec esperado 'alac', obtenido {mp4.info.codec!r}"

    # Etiquetas estándar
    assert mp4.tags["\xa9nam"] == ["Come Together"]          # ©nam
    assert mp4.tags["\xa9ART"] == ["The Beatles"]            # ©ART (artista de la pista)
    assert mp4.tags["aART"] == ["The Beatles"]               # aART
    assert mp4.tags["\xa9alb"] == ["Abbey Road"]             # ©alb
    assert mp4.tags["\xa9day"] == ["1969"]                   # ©day
    assert mp4.tags["trkn"] == [(1, 3)]                      # trkn=(n, total)
    assert mp4.tags["disk"] == [(1, 1)]                      # disk=(medio, medios_total)

    # Portada (covr)
    assert "covr" in mp4.tags, "Falta la etiqueta covr (portada)"
    covers = mp4.tags["covr"]
    assert len(covers) == 1
    cover = covers[0]
    assert isinstance(cover, MP4Cover)
    # Verificamos que los bytes de la portada coinciden
    assert cover == MP4Cover(portada_bytes, imageformat=MP4Cover.FORMAT_JPEG)

    # ── Etiquetas libres de MusicBrainz ──────────────────────────────────
    assert (mp4.tags["----:com.apple.iTunes:MusicBrainz Album Id"]
            == [album_ejemplo.release_id.encode("utf-8")])
    assert (mp4.tags["----:com.apple.iTunes:MusicBrainz Artist Id"]
            == [album_ejemplo.artista_id.encode("utf-8")])
    assert (mp4.tags["----:com.apple.iTunes:MusicBrainz Release Group Id"]
            == [album_ejemplo.release_group_id.encode("utf-8")])
    assert (mp4.tags["----:com.apple.iTunes:MusicBrainz Track Id"]
            == [pista.recording_id.encode("utf-8")])


def test_codificar_sin_portada(tmp_path: Path, album_ejemplo: Album):
    """Codificar sin portada (portada=None) no incluye la etiqueta covr."""
    raiz = tmp_path / "cd-bandeja"
    dir_album = raiz / "The Beatles" / "Abbey Road"
    dir_album.mkdir(parents=True)
    destino = dir_album / "01 Come Together.m4a"

    wav = tmp_path / "entrada.wav"
    _generar_silencio(wav, duracion=0.5)

    pista = album_ejemplo.pistas[0]

    codificar(wav=wav, destino=destino, album=album_ejemplo, pista=pista,
              portada=None)

    assert destino.exists()

    from mutagen.mp4 import MP4
    mp4 = MP4(str(destino))
    assert mp4.info.codec == "alac"
    # Sin portada
    assert "covr" not in mp4.tags


def test_codificar_sin_mbids(tmp_path: Path, album_sin_ids: Album):
    """Un álbum sin MBIDs no incluye las etiquetas libres de MusicBrainz."""
    raiz = tmp_path / "cd-bandeja"
    dir_album = raiz / "CD desconocido" / "CD desconocido (2026-11-27 18:40)"
    dir_album.mkdir(parents=True)
    destino = dir_album / "01 Pista 01.m4a"

    wav = tmp_path / "entrada.wav"
    _generar_silencio(wav, duracion=0.5)

    pista = album_sin_ids.pistas[0]

    codificar(wav=wav, destino=destino, album=album_sin_ids, pista=pista,
              portada=None)

    assert destino.exists()

    from mutagen.mp4 import MP4
    mp4 = MP4(str(destino))

    # Las etiquetas libres de MB no deben estar presentes
    assert "----:com.apple.iTunes:MusicBrainz Album Id" not in mp4.tags
    assert "----:com.apple.iTunes:MusicBrainz Artist Id" not in mp4.tags
    assert "----:com.apple.iTunes:MusicBrainz Release Group Id" not in mp4.tags
    assert "----:com.apple.iTunes:MusicBrainz Track Id" not in mp4.tags

    # Pero las estándar sí
    assert mp4.tags["\xa9nam"] == ["Pista 01"]
    assert mp4.tags["\xa9ART"] == ["CD desconocido"]
    assert mp4.tags["aART"] == ["CD desconocido"]
    assert mp4.tags["\xa9alb"] == ["CD desconocido (2026-11-27 18:40)"]
    assert "\xa9day" not in mp4.tags  # sin año
    assert mp4.tags["trkn"] == [(1, 1)]
    assert mp4.tags["disk"] == [(1, 1)]


def test_codificar_limpia_temporal_si_falla(tmp_path: Path, album_ejemplo: Album):
    """Si ffmpeg falla, el temporal se borra y .trabajo/ queda limpio."""
    raiz = tmp_path / "cd-bandeja"
    dir_album = raiz / "The Beatles" / "Abbey Road"
    dir_album.mkdir(parents=True)
    destino = dir_album / "01 Come Together.m4a"

    # WAV que no existe -> ffmpeg fallará
    wav = tmp_path / "no_existe.wav"

    pista = album_ejemplo.pistas[0]

    with pytest.raises(Exception):
        codificar(wav=wav, destino=destino, album=album_ejemplo, pista=pista,
                  portada=None)

    # El destino no debe existir
    assert not destino.exists()

    # .trabajo/ debe estar vacío
    trabajo = raiz / ".trabajo"
    if trabajo.exists():
        contenidos = list(trabajo.iterdir())
        assert contenidos == [], f".trabajo/ no está vacío tras fallo: {contenidos}"


def test_ffmpeg_escribe_fuera_de_la_carpeta_del_album(tmp_path: Path, album_ejemplo: Album, monkeypatch):
    """Jellyfin vigila la carpeta del álbum: mientras ffmpeg escribe, el
    fichero no puede estar ahí (vería una canción a medias)."""
    import subprocess as sp
    import cd_bandeja.codificar as cod

    raiz = tmp_path / "cd-bandeja"
    dir_album = raiz / "The Beatles" / "Abbey Road"
    dir_album.mkdir(parents=True)
    destino = dir_album / "01 Come Together.m4a"
    wav = tmp_path / "entrada.wav"
    _generar_silencio(wav)
    salidas = []
    real = sp.run

    def espia(args, *a, **k):
        if args and args[0] == "ffmpeg":
            salidas.append(Path(args[-1]))
            assert not destino.exists()
        return real(args, *a, **k)

    monkeypatch.setattr(cod.subprocess, "run", espia)
    codificar(wav, destino, album_ejemplo, album_ejemplo.pistas[0], None)
    assert salidas and all(s.parent == raiz / ".trabajo" for s in salidas)
    assert destino.is_file()
