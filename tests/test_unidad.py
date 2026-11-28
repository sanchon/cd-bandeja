"""Tests para el módulo unidad.py: Disco, resolver_dispositivo,
contar_pistas_audio, leer_disco, parsear_cdtext y leer_cdtext.

Los fixtures de cdparanoia -Q y cd-info son sintéticos. Las cabeceras de
cd-info («CD-TEXT for Disc:», «CD-TEXT for Track %2d:», «\t%s: %s», «No
CD-TEXT on Disc.») salen de las cadenas del propio binario de la imagen, y
cdparanoia informa por stderr. La tarea 9 los contrastará con un CD real.
"""

import subprocess
from pathlib import Path

from cd_bandeja.unidad import (
    CD_BANDEJA_DISPOSITIVO,
    Disco,
    contar_pistas_audio,
    leer_disco,
    parsear_cdtext,
    resolver_dispositivo,
)

# ── Rutas a los fixtures ────────────────────────────────────────────────────

FIXTURES = Path(__file__).parent / "fixtures"


def _leer_fixture(nombre: str) -> str:
    """Carga un fixture de texto y devuelve su contenido."""
    with open(FIXTURES / nombre, "r", encoding="utf-8") as fh:
        return fh.read()


# ── Tests: contar_pistas_audio ───────────────────────────────────────────────

def test_contar_pistas_audio_5():
    """Un CD de audio con 5 pistas devuelve 5."""
    salida = _leer_fixture("cdparanoia_Q_5_pistas.txt")
    assert contar_pistas_audio(salida) == 5


def test_contar_pistas_audio_0_datos():
    """Un CD de datos (sin pistas de audio) devuelve 0."""
    salida = _leer_fixture("cdparanoia_Q_datos.txt")
    assert contar_pistas_audio(salida) == 0


# ── Tests: parsear_cdtext ───────────────────────────────────────────────────

def test_parsear_cdtext_completo():
    """Con CD-Text completo devuelve artista, título y pistas."""
    salida = _leer_fixture("cdinfo_con_cdtext.txt")
    resultado = parsear_cdtext(salida)
    assert resultado is not None
    assert resultado["artista"] == "The Beatles"
    assert resultado["titulo"] == "Abbey Road"
    assert resultado["pistas"] == {
        1: "Come Together",
        2: "Something",
        3: "Maxwell's Silver Hammer",
        4: "Oh! Darling",
        5: "Octopus's Garden",
    }


def test_parsear_cdtext_sin_cdtext():
    """Un CD sin CD-Text devuelve None."""
    salida = _leer_fixture("cdinfo_sin_cdtext.txt")
    assert parsear_cdtext(salida) is None


def test_parsear_cdtext_solo_pistas():
    """CD-Text que solo tiene pistas (sin PERFORMER ni TITLE)."""
    salida = _leer_fixture("cdinfo_cdtext_solo_pistas.txt")
    resultado = parsear_cdtext(salida)
    assert resultado is not None
    # Sin PERFORMER ni TITLE, las claves no existen o están vacías
    assert resultado.get("artista") in (None, "")
    assert resultado.get("titulo") in (None, "")
    assert resultado["pistas"] == {1: "Uno", 2: "Dos"}


# ── Tests: resolver_dispositivo ─────────────────────────────────────────────

def test_resolver_dispositivo_encuentra_primero(tmp_path: Path):
    """Encuentra el primer dispositivo que coincide con el glob, ordenado."""
    # Creamos symlinks que simulan /dev/disk/by-id/
    (tmp_path / "usb-TSSTcorp_CDDVDW_SE-208DB_R8L6CLF").symlink_to("/dev/sr0")
    (tmp_path / "usb-TSSTcorp_CDDVDW_SE-208DB_R8L6CLF-part1").symlink_to("/dev/sr1")
    (tmp_path / "ata-KINGSTON_SA400S37240G_50026B76823A").symlink_to("/dev/sda")

    patron = str(tmp_path / "usb-TSSTcorp_CDDVDW_SE-208DB_*")
    resultado = resolver_dispositivo(patron)
    assert resultado is not None
    # Debe ser el que NO acaba en -partN
    assert not resultado.endswith("-part1")
    assert "R8L6CLF" in resultado


def test_resolver_dispositivo_ignora_parts(tmp_path: Path):
    """Si todos los matches acaban en -partN, devuelve None."""
    (tmp_path / "usb-TSSTcorp_CDDVDW_SE-208DB_R8L6CLF-part1").symlink_to("/dev/sr1")
    (tmp_path / "usb-TSSTcorp_CDDVDW_SE-208DB_R8L6CLF-part2").symlink_to("/dev/sr2")

    patron = str(tmp_path / "usb-TSSTcorp_CDDVDW_SE-208DB_*")
    resultado = resolver_dispositivo(patron)
    assert resultado is None


def test_resolver_dispositivo_sin_coincidencias(tmp_path: Path):
    """Un glob sin coincidencias devuelve None."""
    patron = str(tmp_path / "no_existe_*")
    assert resolver_dispositivo(patron) is None


def test_resolver_dispositivo_patron_por_defecto():
    """La variable CD_BANDEJA_DISPOSITIVO contiene el patrón por defecto."""
    assert "TSSTcorp_CDDVDW_SE-208DB" in CD_BANDEJA_DISPOSITIVO
    assert CD_BANDEJA_DISPOSITIVO.startswith("/dev/disk/by-id/")


# ── Tests: leer_disco ──────────────────────────────────────────────────────

class _FakeDisc:
    """Simula un objeto discid.Disc."""

    def __init__(self, disc_id: str, toc: str, tracks: int):
        self.id = disc_id
        self.toc_string = toc
        self.tracks = list(range(tracks))  # simula N tracks


def _fake_run_audio_5(*args, **kwargs):
    """Simula cdparanoia -Q con 5 pistas de audio (cdparanoia informa por stderr)."""
    return subprocess.CompletedProcess(
        args=args,
        returncode=0,
        stdout="",
        stderr=_leer_fixture("cdparanoia_Q_5_pistas.txt"),
    )


def _fake_run_datos(*args, **kwargs):
    """Simula cdparanoia -Q con 0 pistas (CD de datos)."""
    return subprocess.CompletedProcess(
        args=args,
        returncode=0,
        stdout="",
        stderr=_leer_fixture("cdparanoia_Q_datos.txt"),
    )


def test_leer_disco_normal():
    """Un CD de audio devuelve un Disco con los datos esperados."""
    def fake_leer(dev, features=None):
        return _FakeDisc("abc123disc", "1+100+200+300", 3)

    disco = leer_disco("/dev/fake", run=_fake_run_audio_5, leer=fake_leer)
    assert disco is not None
    assert disco.disc_id == "abc123disc"
    assert disco.toc == "1+100+200+300"
    assert disco.pistas == 5  # cdparanoia -Q contó 5 pistas de audio


def test_leer_disco_sin_disco():
    """Si no hay disco (DiscError), devuelve None."""
    def fake_leer(dev, features=None):
        raise discid.DiscError("no disc")

    import discid
    disco = leer_disco("/dev/fake", run=_fake_run_audio_5, leer=fake_leer)
    assert disco is None


def test_leer_disco_sin_audio():
    """Un CD de datos (0 pistas de audio) devuelve un Disco con pistas=0: el
    vigilante lo registra una vez como «disco ignorado (sin audio)»."""
    def fake_leer(dev, features=None):
        return _FakeDisc("data000disc", "1+100+200", 2)  # 2 tracks, pero de datos

    disco = leer_disco("/dev/fake", run=_fake_run_datos, leer=fake_leer)
    assert disco is not None and disco.pistas == 0 and disco.disc_id == "data000disc"


def test_cdtext_que_no_llega_es_sin_cdtext():
    # El 2026-11-28 cd-info tardó más de 30 s con un CD desconocido y el
    # vigilante lo tomó por un fallo grave (paró el latido).
    import subprocess
    from cd_bandeja.unidad import leer_cdtext

    def lento(*a, **k):
        raise subprocess.TimeoutExpired(cmd=a[0], timeout=k.get("timeout"))

    def roto(*a, **k):
        raise OSError("no existe cd-info")

    assert leer_cdtext("/dev/sr0", run=lento) is None
    assert leer_cdtext("/dev/sr0", run=roto) is None


def test_duraciones_desde_la_toc():
    from cd_bandeja.unidad import duraciones
    assert duraciones("1 3 1000 150 400 700", 3) == [250 / 75, 300 / 75, 300 / 75]
    # CD Extra: la última de audio acaba 11400 sectores antes de la de datos
    assert duraciones("1 3 90000 150 10000 50000", 2) == [9850 / 75, (50000 - 11400 - 10000) / 75]


def test_leer_fragmento_sin_paranoia_del_centro():
    import subprocess
    from cd_bandeja.unidad import leer_fragmento
    vistos = []

    def run(args, **k):
        vistos.append(args)
        return subprocess.CompletedProcess(args, 0, "", "")

    assert leer_fragmento("/dev/sr0", 2, "/t/f.wav", duracion=240, run=run)
    assert vistos[-1] == ["cdparanoia", "-Z", "-d", "/dev/sr0", "2[0:30.00]-2[0:42.00]", "/t/f.wav"]
    leer_fragmento("/dev/sr0", 3, "/t/f.wav", duracion=20, run=run)       # pista corta
    assert vistos[-1][4] == "3[0:00.00]-3[0:12.00]"


def test_expulsar_desbloquea_antes_y_comprueba(capsys):
    # 2026-11-28: tras ripear, CDROMEJECT devolvía 2 (puerta bloqueada) sin
    # lanzar error y la bandeja no se abría; desbloqueando antes, sí.
    from cd_bandeja import unidad
    llamadas = []

    def ioctl(fd, op, arg=0):
        llamadas.append(op)
        return 0

    assert unidad.expulsar("/dev/sr0", ioctl=ioctl, abrir=lambda d, f: 7, cerrar=lambda fd: None)
    assert llamadas == [unidad.CDROM_LOCKDOOR, unidad.CDROMEJECT]

    def ioctl_que_no_abre(fd, op, arg=0):
        return 2 if op == unidad.CDROMEJECT else 0

    assert not unidad.expulsar("/dev/sr0", ioctl=ioctl_que_no_abre, abrir=lambda d, f: 7,
                               cerrar=lambda fd: None)
    assert "no pude abrir la bandeja" in capsys.readouterr().out
