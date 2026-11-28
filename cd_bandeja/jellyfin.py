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
import urllib.request


def _peticion(url: str, clave: str, metodo: str = "GET") -> urllib.request.Request:
    return urllib.request.Request(
        url, method=metodo, data=b"" if metodo == "POST" else None,
        headers={"Authorization": f'MediaBrowser Token="{clave}"'})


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
