"""Aviso a Jellyfin de que hay un fichero nuevo, para que lo muestre ya.

Se pide un refresco recursivo de la biblioteca que contiene la ruta. Con el
aviso ``/Library/Media/Updated`` no bastaba: la carpeta del álbum se crea antes
que su primera pista y Jellyfin la registraba como «Folder», no como álbum, y
el aviso no la reclasificaba (2026-11-28). La biblioteca «CD en la bandeja» es
pequeña: el refresco tarda segundos. Con ``MetadataRefreshMode=Default`` relee
además las etiquetas y las letras de cada pista (sin él, el título salía del
nombre del fichero y la marca «tiene letra» no se actualizaba).
"""

from __future__ import annotations

import json
import time
import urllib.request


def _peticion(url: str, clave: str, metodo: str = "GET") -> urllib.request.Request:
    return urllib.request.Request(
        url, method=metodo, data=b"" if metodo == "POST" else None,
        headers={"Authorization": f'MediaBrowser Token="{clave}"'})


def _get(abrir, url: str, clave: str):
    with abrir(_peticion(url, clave), timeout=15) as r:
        return json.loads(r.read().decode("utf-8") or "null")


def _biblioteca(abrir, base: str, clave: str, ruta: str) -> str | None:
    """ItemId de la biblioteca que contiene *ruta*."""
    for b in _get(abrir, f"{base}/Library/VirtualFolders", clave) or []:
        if any(ruta == l.rstrip("/") or ruta.startswith(l.rstrip("/") + "/")
               for l in b.get("Locations", [])):
            return b["ItemId"]
    return None


def encolar(url: str, clave: str, ruta_jellyfin: str, abrir=urllib.request.urlopen,
            esperar=time.sleep, intentos: int = 10) -> int:
    """Completa la cola de cada sesión que está escuchando el álbum de la pista
    recién ripeada: le añade al final todas las pistas ya indexadas de ese
    álbum que no tenga, por disco y pista (Jellyfin prepara la cola al darle al
    play y no la amplía sola; así también se recupera si se le dio al play a
    una sola pista o si un aviso anterior no llegó). Espera a que Jellyfin haya
    indexado la pista nueva (hasta ~30 s). Devuelve a cuántas sesiones se
    añadió algo."""
    base = url.rstrip("/")
    try:
        biblioteca = _biblioteca(abrir, base, clave, ruta_jellyfin)
        if biblioteca is None:
            return 0
        item, items = None, []
        for _ in range(intentos):
            datos = _get(abrir, f"{base}/Items?Recursive=true&ParentId={biblioteca}"
                                f"&IncludeItemTypes=Audio&Fields=Path", clave) or {}
            items = datos.get("Items", [])
            item = next((i for i in items if i.get("Path") == ruta_jellyfin), None)
            if item is not None:
                break
            esperar(3)
        if item is None or not item.get("AlbumId"):
            return 0
        album = sorted((i for i in items if i.get("AlbumId") == item["AlbumId"]),
                       key=lambda i: (i.get("ParentIndexNumber") or 1, i.get("IndexNumber") or 0))
        n = 0
        for s in _get(abrir, f"{base}/Sessions?activeWithinSeconds=900", clave) or []:
            sonando = s.get("NowPlayingItem") or {}
            if not s.get("SupportsRemoteControl") or sonando.get("AlbumId") != item["AlbumId"]:
                continue
            cola = {q.get("Id") for q in s.get("NowPlayingQueue") or []} | {sonando.get("Id")}
            faltan = [i["Id"] for i in album if i["Id"] not in cola]
            if faltan:
                with abrir(_peticion(f"{base}/Sessions/{s['Id']}/Playing?playCommand=PlayLast"
                                     f"&itemIds={','.join(faltan)}", clave, "POST"), timeout=15):
                    n += 1
        return n
    except (OSError, ValueError, KeyError, TypeError):
        return 0


def avisar(url: str, clave: str, ruta_jellyfin: str, abrir=urllib.request.urlopen) -> bool:
    """Refresca la biblioteca que contiene *ruta_jellyfin* (ruta vista por Jellyfin).

    Un fallo no detiene el ripeo: se devuelve ``False`` y el llamante lo
    registra (Jellyfin lo verá igualmente en su próximo escaneo).
    """
    base = url.rstrip("/")
    try:
        with abrir(_peticion(f"{base}/Library/VirtualFolders", clave), timeout=15) as r:
            bibliotecas = json.loads(r.read().decode("utf-8") or "[]")
        ids = [b["ItemId"] for b in bibliotecas
               if any(ruta_jellyfin == l.rstrip("/") or ruta_jellyfin.startswith(l.rstrip("/") + "/")
                      for l in b.get("Locations", []))]
        if not ids:
            return False
        with abrir(_peticion(f"{base}/Items/{ids[0]}/Refresh?Recursive=true"
                                f"&MetadataRefreshMode=Default&ImageRefreshMode=Default", clave, "POST"),
                   timeout=15):
            return True
    except (OSError, ValueError, KeyError):
        return False
