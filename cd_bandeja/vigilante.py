"""Vigilante de la bandeja: al meter un CD de audio lo identifica, lo ripea
pista a pista a ALAC y avisa a Jellyfin tras cada pista.

Nunca saca el disco de la unidad (lo pidió Hugo): el CD se queda dentro hasta
que él lo retire. Si lo retira a medias, lo hecho se queda y al volver a
meterlo se sigue por lo que falte.

Variables de entorno (main):
  CD_BANDEJA_DISPOSITIVO   glob del grabador en /dev/disk/by-id
  CD_BANDEJA_RAIZ          raíz de salida dentro del contenedor (/salida)
  JELLYFIN_URL             p. ej. http://servidor.lan:8101
  CD_BANDEJA_JELLYFIN_KEY  clave de API «cd_bandeja» (no se imprime nunca)
  JELLYFIN_RAIZ            la misma raíz vista por Jellyfin (/media/descargas/cd-bandeja)
  CD_BANDEJA_LATIDO        fichero de latido para Monit (/latido-dir/latido)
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
from cd_bandeja.unidad import Disco

INTENTOS_RED = 3        # fallos de MusicBrainz seguidos antes de seguir como desconocido
PAUSA_VUELTA = 5        # segundos entre vueltas del bucle
PAUSA_RED = 60          # segundos tras un fallo de red


@dataclass
class Deps:
    consultar: Callable[[str, str], dict | None]
    portada: Callable[[str], bytes | None]
    cdtext: Callable[[str], dict | None]
    ripear: Callable[[str, int, Path], str]
    codificar: Callable[[Path, Path, Album, Pista, bytes | None], None]
    avisar: Callable[[str], bool]          # ruta relativa a la raíz
    disco_presente: Callable[[str], bool]


def log(msg: str) -> None:
    print(f"{datetime.now():%Y-%m-%d %H:%M:%S} {msg}", flush=True)


# ── Identificación ───────────────────────────────────────────────────────────

def _identificar(disco: Disco, dev: str, deps: Deps, ahora: datetime,
                 desconocido_si_falla_red: bool) -> tuple[Album, bool]:
    """Devuelve (álbum, identificado). Un fallo de red se propaga salvo que se
    pida seguir como desconocido (tras varios intentos fallidos)."""
    try:
        resp = deps.consultar(disco.disc_id, disco.toc)
    except OSError:
        if not desconocido_si_falla_red:
            raise
        resp = None
    album = album_desde_discid(resp, disco.disc_id) if resp else None
    if album is not None:
        return album, True
    return album_desconocido(disco.pistas, ahora, deps.cdtext(dev)), False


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
                   desconocido_si_falla_red: bool = False) -> None:
    """Ripea lo que falte de *disco* en *raiz* (ver el docstring del módulo)."""
    dir_album = est.buscar_por_discid(raiz, disco.disc_id)
    e = est.cargar(dir_album) if dir_album else None

    # Un desconocido que MusicBrainz ya conoce: se rehace con sus datos.
    if e is not None and not e.identificado:
        try:
            resp = deps.consultar(disco.disc_id, disco.toc)
        except OSError:
            resp = None
        if resp and album_desde_discid(resp, disco.disc_id):
            log(f"{disco.disc_id}: ya está en MusicBrainz; rehago el CD desconocido")
            shutil.rmtree(dir_album)
            if not any(dir_album.parent.iterdir()):
                dir_album.parent.rmdir()
            dir_album, e = None, None

    if e is None:
        album, identificado = _identificar(disco, dev, deps, ahora, desconocido_si_falla_red)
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
    for pista in pendientes:
        n = pista.numero
        wav = trabajo / f"pista-{n:02d}.wav"
        r = deps.ripear(dev, n, wav)
        if r == "fallo":
            wav.unlink(missing_ok=True)
            if not deps.disco_presente(dev):
                log(f"disco retirado en la pista {n}; lo hecho se queda")
                return
            log(f"pista {n} con errores (no se pudo leer)")
            if n not in info["con_errores"]:
                info["con_errores"].append(n)
            est.guardar(dir_album, e)
            continue
        prefijo = f"{album.medio}-{n:02d}" if e.medios_total > 1 else f"{n:02d}"
        destino = dir_album / f"{prefijo} {nombre_seguro(pista.titulo)}.m4a"
        deps.codificar(wav, destino, album, pista, portada)
        wav.unlink(missing_ok=True)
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
            log(f"pista {n}/{len(album.pistas)} lista")
        est.guardar(dir_album, e)
        if not deps.avisar(str(destino.relative_to(raiz))):
            log("aviso a Jellyfin fallido (lo verá en su próximo escaneo)")


# ── Bucle ────────────────────────────────────────────────────────────────────

def main() -> None:  # pragma: no cover - se prueba con el contenedor (tarea 9)
    from cd_bandeja import codificar, jellyfin, musicbrainz, ripear, unidad

    patron = os.environ.get("CD_BANDEJA_DISPOSITIVO", unidad.CD_BANDEJA_DISPOSITIVO)
    raiz = Path(os.environ.get("CD_BANDEJA_RAIZ", "/salida"))
    latido = Path(os.environ.get("CD_BANDEJA_LATIDO", "/latido-dir/latido"))
    url = os.environ.get("JELLYFIN_URL", "")
    clave = os.environ.get("CD_BANDEJA_JELLYFIN_KEY", "")
    jf_raiz = os.environ.get("JELLYFIN_RAIZ", "/media/descargas/cd-bandeja").rstrip("/")

    def presente(dev: str) -> bool:
        return unidad.leer_disco(dev) is not None

    deps = Deps(
        consultar=musicbrainz.consultar_discid, portada=musicbrainz.portada,
        cdtext=unidad.leer_cdtext, ripear=ripear.ripear_pista,
        codificar=codificar.codificar,
        avisar=lambda rel: bool(url and clave) and jellyfin.avisar(url, clave, f"{jf_raiz}/{rel}"),
        disco_presente=presente,
    )
    # Latido en un hilo aparte: ripear un disco rayado puede bloquear el bucle
    # durante mucho rato (hasta 2 × 15 min por pista) y Monit daría una falsa
    # alarma. El hilo muere con el proceso, que es lo que vigila Monit.
    def latir() -> None:
        while True:
            try:
                latido.parent.mkdir(parents=True, exist_ok=True)
                latido.write_text(datetime.now().isoformat() + "\n")
            except OSError as exc:
                log(f"no puedo escribir el latido: {exc}")
            time.sleep(30)

    threading.Thread(target=latir, daemon=True).start()
    log(f"vigilando {patron} → {raiz}")
    ultimo, fallos_red = None, 0
    while True:
        dev = unidad.resolver_dispositivo(patron)
        disco = unidad.leer_disco(dev) if dev else None
        if disco is None:
            if ultimo is not None:
                log("bandeja vacía (o disco sin audio)")
            ultimo, fallos_red = None, 0
        elif disco.disc_id != ultimo:
            try:
                procesar_disco(disco, raiz, dev, deps, datetime.now(),
                               desconocido_si_falla_red=fallos_red >= INTENTOS_RED)
                ultimo, fallos_red = disco.disc_id, 0
            except OSError as exc:
                fallos_red += 1
                log(f"MusicBrainz no responde ({exc}); intento {fallos_red}/{INTENTOS_RED}")
                time.sleep(PAUSA_RED)
                continue
            except Exception as exc:  # que un disco raro no tumbe el vigilante
                log(f"ERROR procesando {disco.disc_id}: {exc!r}")
                ultimo = disco.disc_id
        time.sleep(PAUSA_VUELTA)


if __name__ == "__main__":
    main()
