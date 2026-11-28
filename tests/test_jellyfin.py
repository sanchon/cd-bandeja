"""Tests de jellyfin.py (sin red)."""

import io
import json

from cd_bandeja import jellyfin

BIBLIOTECAS = [
    {"Name": "Música", "Locations": ["/media/musica/Music"], "ItemId": "musica"},
    {"Name": "CD en la bandeja", "Locations": ["/media/descargas/cd-bandeja"], "ItemId": "b099"},
]


class Red:
    def __init__(self, caida=False):
        self.peticiones = []
        self.caida = caida

    def __call__(self, req, timeout=None):
        self.peticiones.append((req.get_method(), req.full_url, dict(req.header_items())))
        if self.caida:
            raise OSError("sin red")
        if req.full_url.endswith("/Library/VirtualFolders"):
            return io.BytesIO(json.dumps(BIBLIOTECAS).encode())
        return io.BytesIO(b"")


def test_avisar_reescanea_la_biblioteca_que_contiene_la_ruta():
    # Con solo Media/Updated, una carpeta de álbum creada antes que su primera
    # pista se quedaba como «Folder» y no como álbum (2026-11-28); el refresco
    # recursivo de la biblioteca la reclasifica.
    red = Red()
    ok = jellyfin.avisar("http://jf:8101/", "CLAVE",
                         "/media/descargas/cd-bandeja/Sade/Lovers Rock/01 By Your Side.m4a",
                         abrir=red)
    assert ok
    metodo, url, cab = red.peticiones[-1]
    assert (metodo, url) == ("POST", "http://jf:8101/Items/b099/Refresh?Recursive=true"
                             "&MetadataRefreshMode=Default&ImageRefreshMode=Default")
    assert cab["Authorization"] == 'MediaBrowser Token="CLAVE"'


def test_avisar_sin_biblioteca_o_sin_red_es_false():
    assert not jellyfin.avisar("http://jf:8101", "C", "/media/otra/x.m4a", abrir=Red())
    assert not jellyfin.avisar("http://jf:8101", "C", "/media/descargas/cd-bandeja/a.m4a",
                               abrir=Red(caida=True))


def test_no_confunde_prefijos_de_ruta():
    red = Red()
    assert not jellyfin.avisar("http://jf:8101", "C", "/media/descargas/cd-bandeja-otra/a.m4a",
                               abrir=red)


# --- Añadir a la cola de quien está escuchando el álbum -----------------------

RUTA = "/media/descargas/cd-bandeja/Sade/The Best of Sade/03 Smooth Operator.m4a"


class Jellyfin:
    """Jellyfin falso: la pista nueva aparece tras *tarda* consultas."""

    def __init__(self, sesiones, tarda=0, extra=()):
        self.sesiones, self.tarda, self.post, self.extra = sesiones, tarda, [], list(extra)

    def __call__(self, req, timeout=None):
        url = req.full_url
        if req.get_method() == "POST":
            self.post.append(url)
            return io.BytesIO(b"")
        if "/Items?" in url:
            self.tarda -= 1
            items = [] if self.tarda >= 0 else [
                {"Id": "p3", "AlbumId": "alb", "Path": RUTA, "ParentIndexNumber": 1,
                 "IndexNumber": 3},
                {"Id": "p2", "AlbumId": "alb", "Path": RUTA.replace("03 Smooth", "02 Hang"),
                 "ParentIndexNumber": 1, "IndexNumber": 2},
                {"Id": "x9", "AlbumId": "otro", "Path": "/media/descargas/cd-bandeja/X/Y/01 Z.m4a",
                 "ParentIndexNumber": 1, "IndexNumber": 1}] + self.extra
            return io.BytesIO(json.dumps({"Items": items}).encode())
        if "/Sessions" in url:
            return io.BytesIO(json.dumps(self.sesiones).encode())
        if url.endswith("/Library/VirtualFolders"):
            return io.BytesIO(json.dumps(BIBLIOTECAS).encode())
        raise AssertionError(url)


def _sesion(id_, album, cola, remota=True):
    return {"Id": id_, "SupportsRemoteControl": remota,
            "NowPlayingItem": {"Id": cola[0], "AlbumId": album} if album else None,
            "NowPlayingQueue": [{"Id": i} for i in cola]}


def test_encolar_en_quien_escucha_el_album():
    jf = Jellyfin([_sesion("s1", "alb", ["p1", "p2"]),
                   _sesion("s2", "otro", ["x"]),
                   _sesion("s3", None, []),
                   _sesion("s4", "alb", ["p1", "p2", "p3"])], tarda=2)    # ya la tiene
    n = jellyfin.encolar("http://jf:8101", "C", RUTA, abrir=jf, esperar=lambda s: None)
    assert n == 1
    assert jf.post == ["http://jf:8101/Sessions/s1/Playing?playCommand=PlayLast&itemIds=p3"]


def test_encolar_sin_nadie_escuchando_no_hace_nada():
    jf = Jellyfin([_sesion("s2", "otro", ["x"])])
    assert jellyfin.encolar("http://jf:8101", "C", RUTA, abrir=jf, esperar=lambda s: None) == 0
    assert jf.post == []


def test_encolar_si_la_pista_no_aparece_se_rinde():
    jf = Jellyfin([_sesion("s1", "alb", ["p1"])], tarda=99)
    esperas = []
    assert jellyfin.encolar("http://jf:8101", "C", RUTA, abrir=jf, esperar=esperas.append) == 0
    assert jf.post == [] and len(esperas) >= 5


def test_encolar_sin_red_es_cero():
    assert jellyfin.encolar("http://jf:8101", "C", RUTA, abrir=Red(caida=True),
                            esperar=lambda s: None) == 0


def test_encolar_anade_todas_las_del_album_que_faltan_en_orden():
    # Si la cola solo tiene la pista que suena (p. ej. se le dio al play a una
    # sola, o un aviso anterior no llegó), se añaden todas las del álbum ya
    # ripeadas que falten, por disco y pista, en una sola orden (2026-11-28).
    p1 = {"Id": "p1", "AlbumId": "alb", "Path": RUTA.replace("03 Smooth", "01 Your"),
          "ParentIndexNumber": 1, "IndexNumber": 1}
    d2 = {"Id": "d2", "AlbumId": "alb", "Path": RUTA.replace("03 Smooth", "2-01 Otro"),
          "ParentIndexNumber": 2, "IndexNumber": 1}
    jf = Jellyfin([_sesion("s1", "alb", ["p1"]),
                   _sesion("s2", "alb", ["p1", "p2"]),
                   _sesion("s3", "alb", ["p1", "p2", "p3", "d2"])],        # nada que añadir
                  extra=[d2, p1])
    n = jellyfin.encolar("http://jf:8101", "C", RUTA, abrir=jf, esperar=lambda s: None)
    assert n == 2
    assert jf.post == ["http://jf:8101/Sessions/s1/Playing?playCommand=PlayLast&itemIds=p2,p3,d2",
                       "http://jf:8101/Sessions/s2/Playing?playCommand=PlayLast&itemIds=p3,d2"]
