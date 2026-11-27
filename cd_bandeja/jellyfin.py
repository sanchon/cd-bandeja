"""Aviso a Jellyfin de que hay un fichero nuevo, para que lo escanee ya."""

from __future__ import annotations

import json
import urllib.request


def avisar(url: str, clave: str, ruta_jellyfin: str) -> bool:
    """``POST /Library/Media/Updated`` con la ruta tal como la ve Jellyfin.

    Un fallo no detiene el ripeo: se devuelve ``False`` y el llamante lo
    registra (Jellyfin lo verá igualmente en su próximo escaneo).
    """
    cuerpo = json.dumps({"Updates": [{"Path": ruta_jellyfin, "UpdateType": "Created"}]})
    req = urllib.request.Request(
        f"{url.rstrip('/')}/Library/Media/Updated",
        data=cuerpo.encode("utf-8"),
        method="POST",
        headers={
            "Content-Type": "application/json",
            "Authorization": f'MediaBrowser Token="{clave}"',
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            return 200 <= resp.status < 300
    except OSError:
        return False
