"""Tests del vigilante: procesar_disco con dependencias falsas (sin unidad,
sin red, sin ffmpeg). Las respuestas de MusicBrainz son las reales de
tests/fixtures (Abbey Road, 1 disco; The Wall, 2 discos)."""

import json
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from cd_bandeja.estado import buscar_por_discid, cargar, completo, guardar
from cd_bandeja.unidad import Disco
from cd_bandeja.vigilante import Deps, procesar_disco

FIXTURES = Path(__file__).parent / "fixtures"
ABBEY = ".MaqDLotP30XHeibu5Neig4bQNg-"
WALL_1 = "41GdmCDcsQrpRoQQQOEOg75A_pk-"
WALL_2 = "uDAm7lKUREWYqiy5SA5BJ.OI6QM-"
AHORA = datetime(2026, 11, 27, 18, 40)


def _fixture(nombre):
    return json.loads((FIXTURES / nombre).read_text(encoding="utf-8"))


class Falsas:
    """Dependencias falsas que registran lo que se les pide."""

    def __init__(self, resp=None, ripeo=None, presente=True, red_caida=False):
        self.resp = resp
        self.ripeo = ripeo or {}          # n -> "ok" | "con_errores" | "fallo"
        self.presente = presente
        self.red_caida = red_caida
        self.ripeadas, self.avisos, self.comandos = [], [], []
        self.huellas, self.huellas_pedidas, self.huellas_recibidas = None, 0, []
        self.totales = []
        self.letras, self.letras_pedidas = {}, []
        self.expulsiones = []
        self.oidos, self.album_oido, self.pistas_oidas = 0, None, {}
        self.encoladas = []

    def deps(self):
        return Deps(
            consultar=self.consultar, portada=lambda rid: b"\xff\xd8portada",
            cdtext=lambda dev: None, ripear=self.ripear, codificar=self.codificar,
            avisar=self.avisar, disco_presente=lambda dev: self.presente,
            huellas=self.pedir_huellas, letra=self.pedir_letra,
            expulsar=self.expulsar, por_oido=self.por_oido, oir_pista=self.oir_pista,
            encolar=self.encolar,
        )

    def encolar(self, ruta):
        self.encoladas.append(ruta)

    def por_oido(self, disco, dev):
        self.oidos += 1
        return self.album_oido

    def oir_pista(self, wav, n):
        return self.pistas_oidas.get(n)

    def expulsar(self, dev):
        self.comandos.append(("expulsar", dev))
        self.expulsiones.append(dev)

    def pedir_letra(self, album, pista, segundos):
        self.letras_pedidas.append((pista.numero, segundos))
        return self.letras.get(pista.numero)

    def pedir_huellas(self, disco):
        self.huellas_pedidas += 1
        return self.huellas

    def consultar(self, disc_id, toc):
        if self.red_caida:
            raise OSError("sin red")
        return self.resp

    def ripear(self, dev, n, wav, huellas=None, total=None):
        self.comandos.append(("ripear", dev, n))
        self.huellas_recibidas.append(huellas)
        self.totales.append(total)
        r = self.ripeo.get(n, "verificada" if huellas else "ok")
        if r != "fallo":
            Path(wav).write_bytes(b"RIFF")
            self.ripeadas.append(n)
        return r

    def codificar(self, wav, destino, album, pista, portada):
        Path(destino).write_bytes(b"m4a")

    def avisar(self, ruta):
        self.avisos.append(ruta)
        return True


def _m4a(raiz):
    return sorted(p.name for p in raiz.rglob("*.m4a") if ".trabajo" not in p.parts)


def test_disco_nuevo_completo(tmp_path):
    f = Falsas(resp=_fixture("discid_un_disco.json"))
    procesar_disco(Disco(ABBEY, "toc", 17), tmp_path, "/dev/sr0", f.deps(), AHORA)
    d = tmp_path / "The Beatles" / "Abbey Road"
    assert (d / "01 Come Together.m4a").is_file()
    assert len(_m4a(tmp_path)) == 17
    assert (d / "cover.jpg").read_bytes() == b"\xff\xd8portada"
    assert completo(cargar(d))
    assert len(f.avisos) == 17


def test_sacado_a_mitad(tmp_path):
    f = Falsas(resp=_fixture("discid_un_disco.json"), ripeo={2: "fallo"}, presente=False)
    procesar_disco(Disco(ABBEY, "toc", 17), tmp_path, "/dev/sr0", f.deps(), AHORA)
    d = tmp_path / "The Beatles" / "Abbey Road"
    assert _m4a(tmp_path) == ["01 Come Together.m4a"]
    assert cargar(d).discos[ABBEY]["hechas"] == [1]
    g = Falsas(resp=_fixture("discid_un_disco.json"))
    procesar_disco(Disco(ABBEY, "toc", 17), tmp_path, "/dev/sr0", g.deps(), AHORA)
    assert g.ripeadas == list(range(2, 18))
    assert completo(cargar(d))


def test_con_errores_sigue(tmp_path):
    f = Falsas(resp=_fixture("discid_un_disco.json"), ripeo={2: "con_errores"})
    procesar_disco(Disco(ABBEY, "toc", 17), tmp_path, "/dev/sr0", f.deps(), AHORA)
    e = cargar(tmp_path / "The Beatles" / "Abbey Road")
    assert e.discos[ABBEY]["con_errores"] == [2]
    assert 3 in e.discos[ABBEY]["hechas"] and not completo(e)


def test_fallo_con_disco_dentro_marca_y_sigue(tmp_path):
    f = Falsas(resp=_fixture("discid_un_disco.json"), ripeo={2: "fallo"}, presente=True)
    procesar_disco(Disco(ABBEY, "toc", 17), tmp_path, "/dev/sr0", f.deps(), AHORA)
    e = cargar(tmp_path / "The Beatles" / "Abbey Road")
    assert e.discos[ABBEY]["con_errores"] == [2] and 2 not in e.discos[ABBEY]["hechas"]
    assert 17 in e.discos[ABBEY]["hechas"]


def test_reinsertar_rehace_solo_las_de_errores(tmp_path):
    f = Falsas(resp=_fixture("discid_un_disco.json"), ripeo={2: "con_errores"})
    procesar_disco(Disco(ABBEY, "toc", 17), tmp_path, "/dev/sr0", f.deps(), AHORA)
    g = Falsas(resp=_fixture("discid_un_disco.json"))
    procesar_disco(Disco(ABBEY, "toc", 17), tmp_path, "/dev/sr0", g.deps(), AHORA)
    assert g.ripeadas == [2]
    assert completo(cargar(tmp_path / "The Beatles" / "Abbey Road"))


def test_reinsertar_reinicia_semana(tmp_path):
    f = Falsas(resp=_fixture("discid_un_disco.json"))
    procesar_disco(Disco(ABBEY, "toc", 17), tmp_path, "/dev/sr0", f.deps(), AHORA - timedelta(days=5))
    g = Falsas(resp=_fixture("discid_un_disco.json"))
    procesar_disco(Disco(ABBEY, "toc", 17), tmp_path, "/dev/sr0", g.deps(), AHORA)
    e = cargar(tmp_path / "The Beatles" / "Abbey Road")
    assert e.discos[ABBEY]["entrada"] == AHORA.isoformat()
    assert g.ripeadas == []


def test_desconocido_reinsertado_no_duplica(tmp_path):
    for _ in range(2):
        f = Falsas(resp=None)
        procesar_disco(Disco("desconocido-1", "toc", 3), tmp_path, "/dev/sr0", f.deps(), AHORA)
    assert len(list((tmp_path / "CD desconocido").iterdir())) == 1
    assert _m4a(tmp_path) == ["01 Pista 01.m4a", "02 Pista 02.m4a", "03 Pista 03.m4a"]


def test_doble_disco_mismo_album(tmp_path):
    resp = _fixture("discid_doble_disco.json")
    procesar_disco(Disco(WALL_1, "toc", 13), tmp_path, "/dev/sr0", Falsas(resp=resp).deps(), AHORA)
    e = cargar(buscar_por_discid(tmp_path, WALL_1))
    assert not completo(e)                       # falta el disco 2
    procesar_disco(Disco(WALL_2, "toc", 13), tmp_path, "/dev/sr0", Falsas(resp=resp).deps(), AHORA)
    d = buscar_por_discid(tmp_path, WALL_2)
    assert d == buscar_por_discid(tmp_path, WALL_1)
    nombres = [p.name for p in d.glob("*.m4a")]
    assert any(n.startswith("1-01 ") for n in nombres) and any(n.startswith("2-01 ") for n in nombres)
    assert completo(cargar(d))


def test_red_caida_no_lo_da_por_desconocido(tmp_path):
    f = Falsas(red_caida=True)
    with pytest.raises(Exception):
        procesar_disco(Disco(ABBEY, "toc", 17), tmp_path, "/dev/sr0", f.deps(), AHORA)
    assert not list(tmp_path.iterdir()) or not (tmp_path / "CD desconocido").exists()


def test_red_caida_tras_reintentos_sigue_como_desconocido(tmp_path):
    f = Falsas(red_caida=True)
    procesar_disco(Disco(ABBEY, "toc", 3), tmp_path, "/dev/sr0", f.deps(), AHORA,
                   desconocido_si_falla_red=True)
    assert (tmp_path / "CD desconocido").is_dir()


def test_desconocido_se_reidentifica_al_reinsertar(tmp_path):
    f = Falsas(red_caida=True)
    procesar_disco(Disco(ABBEY, "toc", 17), tmp_path, "/dev/sr0", f.deps(), AHORA,
                   desconocido_si_falla_red=True)
    g = Falsas(resp=_fixture("discid_un_disco.json"))
    procesar_disco(Disco(ABBEY, "toc", 17), tmp_path, "/dev/sr0", g.deps(), AHORA)
    assert buscar_por_discid(tmp_path, ABBEY) == tmp_path / "The Beatles" / "Abbey Road"
    assert not (tmp_path / "CD desconocido").exists()
    assert len(g.ripeadas) == 17


def test_abre_la_bandeja_al_terminar(tmp_path):
    # Hugo cambió de idea el 2026-11-28: al acabar, la bandeja se abre.
    f = Falsas(resp=_fixture("discid_un_disco.json"), ripeo={3: "con_errores"})
    assert procesar_disco(Disco(ABBEY, "toc", 17), tmp_path, "/dev/sr0", f.deps(), AHORA) == "hecho"
    assert f.expulsiones == ["/dev/sr0"]
    assert f.comandos[-1] == ("expulsar", "/dev/sr0")       # después de la última pista


def test_disco_ya_completo_se_abre_enseguida(tmp_path):
    f = Falsas(resp=_fixture("discid_un_disco.json"))
    procesar_disco(Disco(ABBEY, "toc", 17), tmp_path, "/dev/sr0", f.deps(), AHORA)
    g = Falsas(resp=_fixture("discid_un_disco.json"))
    procesar_disco(Disco(ABBEY, "toc", 17), tmp_path, "/dev/sr0", g.deps(), AHORA)
    assert g.expulsiones == ["/dev/sr0"] and g.ripeadas == []


def test_no_abre_si_se_retira_o_falla_la_red(tmp_path):
    f = Falsas(resp=_fixture("discid_un_disco.json"), ripeo={2: "fallo"}, presente=False)
    assert procesar_disco(Disco(ABBEY, "toc", 17), tmp_path, "/dev/sr0", f.deps(), AHORA) == "retirado"
    g = Falsas(red_caida=True)
    with pytest.raises(ErrorRed):
        procesar_disco(Disco(ABBEY, "toc", 17), tmp_path / "b", "/dev/sr0", g.deps(), AHORA)
    assert f.expulsiones == [] and g.expulsiones == []


def test_cdparanoia_nunca_expulsa(tmp_path):
    fuente = (Path(__file__).parent.parent / "cd_bandeja" / "ripear.py").read_text()
    assert "eject" not in fuente and '"-e"' not in fuente


# --- Revisión final -----------------------------------------------------------

from cd_bandeja.vigilante import Bandeja, ErrorRed  # noqa: E402


def test_fallo_de_red_es_error_red(tmp_path):
    f = Falsas(red_caida=True)
    with pytest.raises(ErrorRed):
        procesar_disco(Disco(ABBEY, "toc", 17), tmp_path, "/dev/sr0", f.deps(), AHORA)


def test_otro_oserror_no_se_toma_por_red(tmp_path):
    f = Falsas(resp=_fixture("discid_un_disco.json"))
    d = f.deps()

    def sin_permiso(*a, **k):
        raise PermissionError("/salida")

    d.codificar = sin_permiso
    with pytest.raises(PermissionError) as exc:
        procesar_disco(Disco(ABBEY, "toc", 17), tmp_path, "/dev/sr0", d, AHORA)
    assert not isinstance(exc.value, ErrorRed)


def test_retirado_devuelve_retirado(tmp_path):
    f = Falsas(resp=_fixture("discid_un_disco.json"), ripeo={2: "fallo"}, presente=False)
    r = procesar_disco(Disco(ABBEY, "toc", 17), tmp_path, "/dev/sr0", f.deps(), AHORA)
    assert r == "retirado"
    g = Falsas(resp=_fixture("discid_un_disco.json"))
    assert procesar_disco(Disco(ABBEY, "toc", 17), tmp_path, "/dev/sr0", g.deps(), AHORA) == "hecho"


def test_bandeja_reanuda_si_se_reinserta_rapido():
    b = Bandeja()
    assert b.vuelta(Disco(ABBEY, "t", 17)) == "procesar"
    b.terminado(ABBEY, "retirado")
    # el bucle no llegó a ver la bandeja vacía: vuelve a procesar igualmente
    assert b.vuelta(Disco(ABBEY, "t", 17)) == "procesar"
    b.terminado(ABBEY, "hecho")
    assert b.vuelta(Disco(ABBEY, "t", 17)) == "nada"


def test_bandeja_registra_una_vez_el_disco_sin_audio():
    b = Bandeja()
    assert b.vuelta(Disco("datos", "t", 0)) == "ignorar"
    assert b.vuelta(Disco("datos", "t", 0)) == "nada"
    assert b.vuelta(None) == "vacia"
    assert b.vuelta(None) == "nada"


def test_doble_disco_prefiere_la_edicion_del_disco_1(tmp_path):
    import copy
    resp = _fixture("discid_doble_disco.json")
    procesar_disco(Disco(WALL_1, "toc", 13), tmp_path, "/dev/sr0", Falsas(resp=resp).deps(), AHORA)
    # Para el disco 2, MusicBrainz pone primero otra edición equivalente
    resp2 = copy.deepcopy(resp)
    rid = cargar(buscar_por_discid(tmp_path, WALL_1)).album["release_id"]
    original = next(r for r in resp2["releases"] if r["id"] == rid)
    otra = copy.deepcopy(original)
    otra["id"] = "otra-edicion"
    resp2["releases"].insert(0, otra)
    procesar_disco(Disco(WALL_2, "toc", 13), tmp_path, "/dev/sr0", Falsas(resp=resp2).deps(), AHORA)
    assert buscar_por_discid(tmp_path, WALL_2) == buscar_por_discid(tmp_path, WALL_1)


# --- AccurateRip -------------------------------------------------------------

def test_verificada_cuenta_como_buena(tmp_path, capsys):
    f = Falsas(resp=_fixture("discid_un_disco.json"), ripeo={1: "verificada"})
    f.huellas = [{1}] * 17
    procesar_disco(Disco(ABBEY, "toc", 17), tmp_path, "/dev/sr0", f.deps(), AHORA)
    e = cargar(next(tmp_path.rglob(".cd-bandeja.json")).parent)
    info = next(iter(e.discos.values()))
    assert 1 in info["hechas"] and info["con_errores"] == []
    assert "pista 1/17 lista, verificada con AccurateRip" in capsys.readouterr().out


def test_huellas_se_piden_una_vez_y_llegan_al_ripeo(tmp_path):
    f = Falsas(resp=_fixture("discid_un_disco.json"))
    f.huellas = [{1}] * 17
    procesar_disco(Disco(ABBEY, "toc", 17), tmp_path, "/dev/sr0", f.deps(), AHORA)
    assert f.huellas_pedidas == 1
    assert f.huellas_recibidas == [f.huellas] * 17
    assert f.totales == [17] * 17          # para no leer fuera del disco en la última


def test_sin_huellas_lo_dice_el_log(tmp_path, capsys):
    f = Falsas(resp=_fixture("discid_un_disco.json"))
    procesar_disco(Disco(ABBEY, "toc", 17), tmp_path, "/dev/sr0", f.deps(), AHORA)
    assert "AccurateRip no conoce el disco" in capsys.readouterr().out
    assert f.huellas_recibidas == [None] * 17


# --- Letras --------------------------------------------------------------------

def test_letra_junto_a_cada_pista(tmp_path):
    f = Falsas(resp=_fixture("discid_un_disco.json"))
    f.letras = {1: ("[00:01.00] Here come old flat top", ".lrc"), 2: ("Something", ".txt")}
    procesar_disco(Disco(ABBEY, "toc", 17), tmp_path, "/dev/sr0", f.deps(), AHORA)
    album = next(tmp_path.rglob("01 *.m4a")).parent
    lrc = next(album.glob("01 *.lrc"))
    assert lrc.stem == next(album.glob("01 *.m4a")).stem
    assert lrc.read_text(encoding="utf-8") == "[00:01.00] Here come old flat top"
    assert next(album.glob("02 *.txt")).read_text(encoding="utf-8") == "Something"
    assert not list(album.glob("03 *.lrc")) and not list(album.glob("03 *.txt"))
    assert len(f.letras_pedidas) == 17


def test_letra_antes_del_aviso_a_jellyfin(tmp_path):
    # Si la letra llega después del refresco, Jellyfin no la ve hasta el siguiente.
    f = Falsas(resp=_fixture("discid_un_disco.json"))
    f.letras = {n: ("x", ".lrc") for n in range(1, 18)}
    vistas = []
    original = f.avisar

    def avisar(ruta):
        vistas.append(any(tmp_path.rglob("*.lrc")))
        return original(ruta)
    f.avisar = avisar
    procesar_disco(Disco(ABBEY, "toc", 17), tmp_path, "/dev/sr0", f.deps(), AHORA)
    assert vistas and all(vistas)


# --- Shazam: CD que MusicBrainz no conoce ---------------------------------------

def _abbey():
    from cd_bandeja.musicbrainz import album_desde_discid
    return album_desde_discid(_fixture("discid_un_disco.json"), ABBEY)


def test_desconocido_identificado_por_shazam(tmp_path, capsys):
    f = Falsas(resp=None)
    f.album_oido = _abbey()
    procesar_disco(Disco(ABBEY, "toc", 17), tmp_path, "/dev/sr0", f.deps(), AHORA)
    e = cargar(next(tmp_path.rglob(".cd-bandeja.json")).parent)
    assert e.identificado and e.album["titulo"] == "Abbey Road" and f.oidos == 1
    assert "identificado por Shazam: The Beatles — Abbey Road" in capsys.readouterr().out


def test_shazam_no_se_usa_si_musicbrainz_lo_conoce(tmp_path):
    f = Falsas(resp=_fixture("discid_un_disco.json"))
    procesar_disco(Disco(ABBEY, "toc", 17), tmp_path, "/dev/sr0", f.deps(), AHORA)
    assert f.oidos == 0


def test_desconocido_con_canciones_reconocidas_una_a_una(tmp_path):
    f = Falsas(resp=None)
    f.pistas_oidas = {1: {"titulo": "Hey Jude", "artista": "The Beatles", "album": "1"}}
    procesar_disco(Disco(ABBEY, "toc", 3), tmp_path, "/dev/sr0", f.deps(), AHORA)
    d = next(tmp_path.rglob(".cd-bandeja.json")).parent
    assert sorted(p.name for p in d.glob("*.m4a")) == ["01 Hey Jude.m4a", "02 Pista 02.m4a",
                                                       "03 Pista 03.m4a"]
    p1 = cargar(d).discos[ABBEY]["pistas"][0]
    assert (p1["titulo"], p1["artista"]) == ("Hey Jude", "The Beatles")
    assert not cargar(d).identificado          # el álbum sigue sin saberse


def test_reinsertar_desconocido_que_shazam_ya_reconoce(tmp_path):
    f = Falsas(resp=None)
    procesar_disco(Disco(ABBEY, "toc", 17), tmp_path, "/dev/sr0", f.deps(), AHORA)
    g = Falsas(resp=None)
    g.album_oido = _abbey()
    procesar_disco(Disco(ABBEY, "toc", 17), tmp_path, "/dev/sr0", g.deps(), AHORA)
    assert g.oidos == 1                         # una sola escucha, no dos
    assert [p.parent.name for p in tmp_path.rglob(".cd-bandeja.json")] == ["Abbey Road"]


def test_tirada_que_accuraterip_no_tiene_deja_de_leer_dos_veces(tmp_path, capsys):
    # The Best of Sade (2026-11-28): AccurateRip conocía el disco pero no esa
    # tirada; ni la rápida ni la paranoica coincidían y cada pista se leía dos
    # veces. Tras una paranoica limpia sin coincidencia, el resto va sin huellas.
    f = Falsas(resp=_fixture("discid_un_disco.json"), ripeo={1: "ok"})
    f.huellas = [{1}] * 17
    procesar_disco(Disco(ABBEY, "toc", 17), tmp_path, "/dev/sr0", f.deps(), AHORA)
    assert f.huellas_recibidas[0] == f.huellas
    assert f.huellas_recibidas[1:] == [None] * 16
    assert "AccurateRip no tiene esta tirada" in capsys.readouterr().out


def test_cada_pista_se_encola_tras_el_aviso(tmp_path):
    # Quien ya está escuchando el álbum en Jellyfin la recibe al final de su cola.
    f = Falsas(resp=_fixture("discid_un_disco.json"))
    procesar_disco(Disco(ABBEY, "toc", 17), tmp_path, "/dev/sr0", f.deps(), AHORA)
    assert f.encoladas == f.avisos and len(f.encoladas) == 17
