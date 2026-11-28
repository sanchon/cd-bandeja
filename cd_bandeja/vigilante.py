"""Vigilante de la bandeja: al meter un CD de audio lo identifica, lo ripea
pista a pista a ALAC y avisa a Jellyfin tras cada pista.

Al terminar un disco abre la bandeja (Hugo cambió de idea el 2026-11-28; al
principio no la quería abrir nunca). Si lo retira a medias, lo hecho se queda
y al volver a meterlo se sigue por lo que falte.

Variables de entorno (main):
  CD_BANDEJA_DISPOSITIVO   glob del grabador en /dev/disk/by-id
  CD_BANDEJA_RAIZ          raíz de salida dentro del contenedor (/salida)
  JELLYFIN_URL             p. ej. http://servidor.lan:8101
  CD_BANDEJA_JELLYFIN_KEY  clave de API «cd_bandeja» (no se imprime nunca)
  JELLYFIN_RAIZ            la misma raíz vista por Jellyfin (/media/descargas/cd-bandeja)
  CD_BANDEJA_LATIDO        fichero de latido para Monit (/latido-dir/latido)
  CD_BANDEJA_DESFASE       desfase de lectura de la unidad en muestras (+6 en el
                           SE-208DB, DriveOffsets.bin de AccurateRip)
"""

from __future__ import annotations

import os
import shutil
import sys
import threading
import time
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path
from typing import Callable

from cd_bandeja import estado as est
from cd_bandeja.musicbrainz import Album, Pista, album_desconocido, album_desde_discid
from cd_bandeja.nombres import nombre_seguro
from cd_bandeja import letras
from cd_bandeja.unidad import Disco

INTENTOS_RED = 3        # fallos de MusicBrainz seguidos antes de seguir como desconocido
PAUSA_VUELTA = 5        # segundos entre vueltas del bucle
PAUSA_RED = 60          # segundos tras un fallo de red


@dataclass
class Deps:
    consultar: Callable[[str, str], dict | None]
    portada: Callable[[str], bytes | None]
    cdtext: Callable[[str], dict | None]
    ripear: Callable[[str, int, Path, list[set[int]] | None, int], str]  # …, huellas, total
    codificar: Callable[[Path, Path, Album, Pista, bytes | None], None]
    avisar: Callable[[str], bool]          # ruta relativa a la raíz
    disco_presente: Callable[[str], bool]
    # Huellas de AccurateRip por pista (None si no conoce el disco)
    huellas: Callable[[Disco], list[set[int]] | None] = lambda disco: None
    # Letra de LrcLib: (texto, ".lrc" | ".txt") o None; recibe la duración en s
    letra: Callable[[Album, Pista, float | None], tuple[str, str] | None] = \
        lambda album, pista, segundos: None
    expulsar: Callable[[str], None] = lambda dev: None   # abre la bandeja
    # Shazam (CD que MusicBrainz no conoce): álbum por fragmentos y pista a pista
    por_oido: Callable[[Disco, str], Album | None] = lambda disco, dev: None
    oir_pista: Callable[[Path, int], dict | None] = lambda wav, n: None
    # Añadir la pista a la cola de quien ya escucha el álbum (ruta relativa)
    encolar: Callable[[str], None] = lambda ruta: None


class ErrorRed(Exception):
    """MusicBrainz no responde: se reintenta; no es «disco desconocido»."""


class Bandeja:
    """Qué hacer en cada vuelta del bucle según lo que hay en la unidad.

    vuelta(disco) devuelve "procesar", "ignorar" (disco sin audio, se registra
    una vez), "vacia" (se acaba de sacar) o "nada". terminado(id, r) anota el
    resultado de procesar: si fue "retirado", el mismo disco se vuelve a
    procesar aunque el bucle no haya llegado a ver la bandeja vacía.
    """

    def __init__(self) -> None:
        self.ultimo: str | None = None

    def vuelta(self, disco: Disco | None) -> str:
        if disco is None:
            if self.ultimo is None:
                return "nada"
            self.ultimo = None
            return "vacia"
        if disco.disc_id == self.ultimo:
            return "nada"
        if disco.pistas == 0:
            self.ultimo = disco.disc_id
            return "ignorar"
        return "procesar"

    def terminado(self, disc_id: str, resultado: str) -> None:
        self.ultimo = None if resultado == "retirado" else disc_id


def log(msg: str) -> None:
    print(f"{datetime.now():%Y-%m-%d %H:%M:%S} {msg}", flush=True)


# ── Identificación ───────────────────────────────────────────────────────────

def _por_oido(disco: Disco, dev: str, deps: Deps) -> Album | None:
    album = deps.por_oido(disco, dev)
    if album is not None:
        log(f"identificado por Shazam: {album.artista} — {album.titulo}")
    return album


def _identificar(disco: Disco, dev: str, deps: Deps, ahora: datetime,
                 desconocido_si_falla_red: bool,
                 preferidas: set[str], conocido: Album | None = None) -> tuple[Album, bool]:
    """Devuelve (álbum, identificado). Un fallo de red se propaga salvo que se
    pida seguir como desconocido (tras varios intentos fallidos). Si
    MusicBrainz no conoce el disc ID, se prueba con Shazam."""
    if conocido is not None:
        return conocido, True
    try:
        resp = deps.consultar(disco.disc_id, disco.toc)
    except OSError as exc:
        if not desconocido_si_falla_red:
            raise ErrorRed(str(exc)) from exc
        resp = None
    album = album_desde_discid(resp, disco.disc_id, preferidas) if resp else None
    if album is not None:
        return album, True
    album = _por_oido(disco, dev, deps)
    if album is not None:
        return album, True
    return album_desconocido(disco.pistas, ahora, deps.cdtext(dev)), False


def _releases_en_bandeja(raiz: Path) -> set[str]:
    ids = set()
    for f in raiz.glob("*/*/.cd-bandeja.json"):
        try:
            rid = est.cargar(f.parent).album.get("release_id")
        except (OSError, ValueError, TypeError):
            continue
        if rid:
            ids.add(rid)
    return ids


def _buscar_por_release(raiz: Path, release_id: str) -> Path | None:
    for f in raiz.glob("*/*/.cd-bandeja.json"):
        try:
            if est.cargar(f.parent).album.get("release_id") == release_id:
                return f.parent
        except (OSError, ValueError, TypeError):
            continue
    return None


def _carpeta_nueva(raiz: Path, album: Album) -> Path:
    base = raiz / nombre_seguro(album.artista) / nombre_seguro(album.titulo)
    d, n = base, 2
    while d.exists():                       # otra edición con el mismo nombre
        d = base.with_name(f"{base.name} ({n})")
        n += 1
    return d


def _album_del_disco(e: est.Estado, disc_id: str) -> Album:
    a = dict(e.album)
    info = e.discos[disc_id]
    a["medio"] = info["medio"]
    a["medios_total"] = e.medios_total
    a["pistas"] = [Pista(**p) for p in info["pistas"]]
    return Album(**a)


# ── Proceso de un disco ──────────────────────────────────────────────────────

def procesar_disco(disco: Disco, raiz: Path, dev: str, deps: Deps, ahora: datetime,
                   desconocido_si_falla_red: bool = False) -> str:
    """Ripea lo que falte de *disco* en *raiz* (ver el docstring del módulo).

    Devuelve "hecho" o "retirado" (el disco se sacó a medias). Lanza ErrorRed
    si MusicBrainz no responde; cualquier otro error se propaga tal cual."""
    dir_album = est.buscar_por_discid(raiz, disco.disc_id)
    e = est.cargar(dir_album) if dir_album else None

    # Un desconocido que MusicBrainz ya conoce: se rehace con sus datos.
    conocido = None
    if e is not None and not e.identificado:
        try:
            resp = deps.consultar(disco.disc_id, disco.toc)
        except OSError:
            resp = None
        conocido = album_desde_discid(resp, disco.disc_id, _releases_en_bandeja(raiz)) \
            if resp else None
        if conocido is None:
            conocido = _por_oido(disco, dev, deps)
        if conocido is not None:
            log(f"{disco.disc_id}: ya sé qué disco es; rehago el CD desconocido")
            shutil.rmtree(dir_album)
            if not any(dir_album.parent.iterdir()):
                dir_album.parent.rmdir()
            dir_album, e = None, None

    if e is None:
        album, identificado = _identificar(disco, dev, deps, ahora, desconocido_si_falla_red,
                                           _releases_en_bandeja(raiz), conocido)
        dir_album = (_buscar_por_release(raiz, album.release_id) if album.release_id else None) \
            or _carpeta_nueva(raiz, album)
        dir_album.mkdir(parents=True, exist_ok=True)
        if (dir_album / ".cd-bandeja.json").exists():
            e = est.cargar(dir_album)                    # otro disco del mismo álbum
        else:
            meta = asdict(album)
            meta["pistas"] = []
            e = est.Estado(album=meta, identificado=identificado,
                           medios_total=album.medios_total)
        e.discos[disco.disc_id] = {
            "medio": album.medio, "pistas_total": len(album.pistas),
            "hechas": [], "con_errores": [], "entrada": ahora.isoformat(),
            "pistas": [asdict(p) for p in album.pistas],
        }
        log(f"disco detectado: {album.artista} — {album.titulo} "
            f"(disco {album.medio}/{album.medios_total}, {len(album.pistas)} pistas)")
    else:
        log(f"disco ya conocido: {dir_album.relative_to(raiz)}; su semana vuelve a empezar")
    e.discos[disco.disc_id]["entrada"] = ahora.isoformat()
    est.guardar(dir_album, e)

    portada = None
    cover = dir_album / "cover.jpg"
    if cover.exists():
        portada = cover.read_bytes()
    elif e.album.get("release_id"):
        portada = deps.portada(e.album["release_id"])
        if portada:
            cover.write_bytes(portada)

    album = _album_del_disco(e, disco.disc_id)
    info = e.discos[disco.disc_id]
    trabajo = raiz / ".trabajo"
    trabajo.mkdir(exist_ok=True)
    pendientes = [p for p in album.pistas
                  if p.numero not in info["hechas"] or p.numero in info["con_errores"]]
    huellas = deps.huellas(disco) if pendientes else None
    if pendientes:
        log(f"AccurateRip conoce el disco ({len(huellas)} pistas): lectura rápida y verificada"
            if huellas else "AccurateRip no conoce el disco: lectura con paranoia")
    for pista in pendientes:
        n = pista.numero
        wav = trabajo / f"pista-{n:02d}.wav"
        r = deps.ripear(dev, n, wav, huellas, disco.pistas)
        if huellas and r == "ok":
            # Paranoia limpia y aun así sin coincidencia: AccurateRip conoce el
            # disco pero no esta tirada. No vale la pena leer dos veces el resto.
            log("AccurateRip no tiene esta tirada del disco: el resto, con paranoia")
            huellas = None
        if r == "fallo":
            wav.unlink(missing_ok=True)
            if not deps.disco_presente(dev):
                log(f"disco retirado en la pista {n}; lo hecho se queda")
                return "retirado"
            log(f"pista {n} con errores (no se pudo leer)")
            if n not in info["con_errores"]:
                info["con_errores"].append(n)
            est.guardar(dir_album, e)
            continue
        if not e.identificado:
            oido = deps.oir_pista(wav, n)
            if oido:
                pista.titulo, pista.artista = oido["titulo"], oido.get("artista") or pista.artista
                for p in info["pistas"]:
                    if p["numero"] == n:
                        p["titulo"], p["artista"] = pista.titulo, pista.artista
                log(f"pista {n} reconocida por Shazam: {pista.artista} — {pista.titulo}")
        prefijo = f"{album.medio}-{n:02d}" if e.medios_total > 1 else f"{n:02d}"
        destino = dir_album / f"{prefijo} {nombre_seguro(pista.titulo)}.m4a"
        segundos = letras.duracion(wav)
        deps.codificar(wav, destino, album, pista, portada)
        wav.unlink(missing_ok=True)
        for viejo in (destino.with_suffix(".lrc"), destino.with_suffix(".txt")):
            viejo.unlink(missing_ok=True)       # de una lectura anterior de la pista
        letra = deps.letra(album, pista, segundos)
        if letra:
            destino.with_suffix(letra[1]).write_text(letra[0], encoding="utf-8")
        if n not in info["hechas"]:
            info["hechas"].append(n)
            info["hechas"].sort()
        if r == "con_errores":
            if n not in info["con_errores"]:
                info["con_errores"].append(n)
            log(f"pista {n}/{len(album.pistas)} lista, con errores de lectura")
        else:
            if n in info["con_errores"]:
                info["con_errores"].remove(n)
            extra = ", verificada con AccurateRip" if r == "verificada" else ""
            log(f"pista {n}/{len(album.pistas)} lista{extra}")
        est.guardar(dir_album, e)
        if not deps.avisar(str(destino.relative_to(raiz))):
            log("aviso a Jellyfin fallido (lo verá en su próximo escaneo)")
        deps.encolar(str(destino.relative_to(raiz)))
    errores = len(info["con_errores"])
    log("disco terminado" + (f" con {errores} pistas con errores" if errores else "")
        + "; abro la bandeja")
    deps.expulsar(dev)
    return "hecho"


# ── Bucle ────────────────────────────────────────────────────────────────────

def main() -> None:  # pragma: no cover - se prueba con el contenedor (tarea 9)
    from cd_bandeja import accuraterip, codificar, jellyfin, musicbrainz, ripear, shazam, unidad

    patron = os.environ.get("CD_BANDEJA_DISPOSITIVO", unidad.CD_BANDEJA_DISPOSITIVO)
    raiz = Path(os.environ.get("CD_BANDEJA_RAIZ", "/salida"))
    latido = Path(os.environ.get("CD_BANDEJA_LATIDO", "/latido-dir/latido"))
    url = os.environ.get("JELLYFIN_URL", "")
    clave = os.environ.get("CD_BANDEJA_JELLYFIN_KEY", "")
    jf_raiz = os.environ.get("JELLYFIN_RAIZ", "/media/descargas/cd-bandeja").rstrip("/")
    desfase = int(os.environ.get("CD_BANDEJA_DESFASE", "0"))

    def presente(dev: str) -> bool:
        try:
            d = unidad.leer_disco(dev)
        except Exception:
            return False
        return d is not None and d.pistas > 0

    def por_oido(disco: Disco, dev: str) -> Album | None:
        durs = unidad.duraciones(disco.toc, disco.pistas)
        trabajo = raiz / ".trabajo"
        trabajo.mkdir(exist_ok=True)
        oidos = []
        for n in range(1, min(shazam.PISTAS_A_ESCUCHAR, disco.pistas) + 1):
            wav = trabajo / f"oido-{n:02d}.wav"
            oidos.append(shazam.reconocer(wav)
                         if unidad.leer_fragmento(dev, n, wav, durs[n - 1]) else None)
            wav.unlink(missing_ok=True)
        log("Shazam: " + "; ".join(f"{o['artista']} — {o['titulo']} ({o['album']})" if o else "?"
                                   for o in oidos))
        return shazam.album_por_shazam(oidos, durs, musicbrainz.buscar_ediciones,
                                       musicbrainz.edicion)

    cola_candado = threading.Lock()

    def encolar(rel: str) -> None:
        # En un hilo: esperar a que Jellyfin indexe la pista no frena el ripeo.
        # Con candado: cada hilo completa la cola con todo el álbum, y dos a la
        # vez verían la misma cola y añadirían dos veces las mismas pistas.
        def tarea() -> None:
            with cola_candado:
                n = jellyfin.encolar(url, clave, f"{jf_raiz}/{rel}")
            if n:
                log(f"cola completada con el álbum en {n} reproducción(es) en curso "
                    f"(nueva: {Path(rel).name})")
        if url and clave:
            threading.Thread(target=tarea, daemon=True).start()

    deps = Deps(
        consultar=musicbrainz.consultar_discid, portada=musicbrainz.portada,
        cdtext=unidad.leer_cdtext,
        ripear=lambda dev, n, wav, h, total: ripear.ripear_pista(dev, n, wav, h, desfase=desfase,
                                                                 total=total),
        codificar=codificar.codificar,
        avisar=lambda rel: bool(url and clave) and jellyfin.avisar(url, clave, f"{jf_raiz}/{rel}"),
        disco_presente=presente,
        huellas=lambda disco: accuraterip.consultar(disco.toc, disco.pistas),
        expulsar=unidad.expulsar,
        encolar=encolar,
        por_oido=por_oido,
        oir_pista=lambda wav, n: shazam.reconocer_pista(wav),
        letra=lambda album, pista, s: letras.buscar(pista.artista or album.artista, pista.titulo,
                                                    album.titulo, s),
    )
    # Latido en un hilo aparte: ripear un disco rayado puede bloquear el bucle
    # durante mucho rato (hasta 2 × 15 min por pista) y Monit daría una falsa
    # alarma. Si un disco falla por algo que no es la red (permisos, disco
    # lleno, falta una herramienta), el latido se para a propósito: así Monit
    # avisa en vez de fallar en silencio. Vuelve con el siguiente disco bueno.
    sano = threading.Event()
    sano.set()

    def latir() -> None:
        while True:
            if sano.is_set():
                try:
                    latido.parent.mkdir(parents=True, exist_ok=True)
                    latido.write_text(datetime.now().isoformat() + "\n")
                except OSError as exc:
                    log(f"no puedo escribir el latido: {exc}")
            time.sleep(30)

    threading.Thread(target=latir, daemon=True).start()
    trabajo = raiz / ".trabajo"
    if trabajo.is_dir():                       # restos de una parada a medias
        shutil.rmtree(trabajo, ignore_errors=True)
    log(f"vigilando {patron} → {raiz}")
    bandeja, fallos_red = Bandeja(), 0
    while True:
        try:
            dev = unidad.resolver_dispositivo(patron)
            disco = unidad.leer_disco(dev) if dev else None
        except Exception as exc:               # p. ej. cdparanoia -Q colgado
            log(f"no puedo leer la unidad: {exc!r}")
            time.sleep(PAUSA_VUELTA)
            continue
        accion = bandeja.vuelta(disco)
        if accion == "vacia":
            log("bandeja vacía")
            fallos_red = 0
        elif accion == "ignorar":
            log(f"disco ignorado (sin audio): {disco.disc_id}")
        elif accion == "procesar":
            try:
                r = procesar_disco(disco, raiz, dev, deps, datetime.now(),
                                   desconocido_si_falla_red=fallos_red >= INTENTOS_RED)
                bandeja.terminado(disco.disc_id, r)
                fallos_red = 0
                sano.set()
            except ErrorRed as exc:
                fallos_red += 1
                log(f"MusicBrainz no responde ({exc}); intento {fallos_red}/{INTENTOS_RED}")
                time.sleep(PAUSA_RED)
                continue
            except Exception as exc:
                log(f"ERROR procesando {disco.disc_id}: {exc!r} — paro el latido para que avise Monit")
                bandeja.terminado(disco.disc_id, "hecho")
                sano.clear()
        time.sleep(PAUSA_VUELTA)

if __name__ == "__main__":
    main()
