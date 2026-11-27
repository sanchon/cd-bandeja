"""Estado de un álbum en cd-bandeja: qué discos lo componen, qué pistas se han
ripeado, si está identificado en MusicBrainz y si ya se copió a Apple Music.

Solo usa la librería estándar y es compatible con Python 3.10, porque el
eslabón nocturno del host (Python 3.10) también importa este módulo.
"""

from __future__ import annotations

import json
import os
import tempfile
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path


@dataclass
class Estado:
    """Estado de un álbum en la bandeja de CD.

    Atributos
    ---------
    album:
        Diccionario con los campos de ``Album`` (artista, titulo, anio,
        release_id, artista_id, release_group_id, medio, medios_total,
        pistas).  Es un dict en vez de una dataclass para no acoplarse a
        ``musicbrainz.py`` desde el eslabón del host.
    identificado:
        ``True`` si MusicBrainz identificó el álbum; ``False`` si es un «CD
        desconocido».
    medios_total:
        Número total de discos del álbum (1 para la mayoría).
    discos:
        Diccionario ``disc_id → info`` donde *info* es un dict con las claves
        ``medio`` (int), ``pistas_total`` (int), ``hechas`` (list[int]),
        ``con_errores`` (list[int]) y ``entrada`` (str ISO 8601).
    copiado:
        Fecha ISO en que se copió a Apple Music, o ``None`` si aún no.
    """

    album: dict = field(default_factory=dict)
    identificado: bool = False
    medios_total: int = 1
    discos: dict[str, dict] = field(default_factory=dict)
    copiado: str | None = None


# ── Serialización ────────────────────────────────────────────────────────────

def _ruta_estado(dir_album: Path) -> Path:
    """Devuelve la ruta del fichero .cd-bandeja.json dentro de *dir_album*."""
    return dir_album / ".cd-bandeja.json"


def cargar(dir_album: Path) -> Estado:
    """Carga el :class:`Estado` desde ``.cd-bandeja.json`` en *dir_album*.

    Lanza :exc:`FileNotFoundError` si el fichero no existe.
    """
    ruta = _ruta_estado(dir_album)
    with open(ruta, "r", encoding="utf-8") as fh:
        datos = json.load(fh)
    return Estado(**datos)


def guardar(dir_album: Path, e: Estado) -> None:
    """Guarda *e* en ``.cd-bandeja.json`` de forma atómica.

    Escribe en un fichero temporal dentro del mismo directorio y luego lo
    renombra con :func:`os.replace`, que es atómico en POSIX.
    """
    ruta = _ruta_estado(dir_album)
    dir_album.mkdir(parents=True, exist_ok=True)

    # Escribir en un temporal en el mismo directorio (mismo sistema de
    # archivos) para que os.replace sea atómico.
    fd, tmp = tempfile.mkstemp(
        suffix=".json", prefix=".cd-bandeja-", dir=dir_album
    )
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(asdict(e), fh, ensure_ascii=False, indent=2)
        os.replace(tmp, ruta)
    except BaseException:
        # Limpiar el temporal si algo falla antes del replace
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


# ── Búsqueda ─────────────────────────────────────────────────────────────────

def buscar_por_discid(raiz: Path, disc_id: str) -> Path | None:
    """Busca un álbum por su *disc_id* en ``raiz/*/*/.cd-bandeja.json``.

    Returns
    -------
    Path | None
        El directorio del álbum si se encuentra el *disc_id*, o ``None``.
    """
    # raiz/<Artista>/<Álbum>/.cd-bandeja.json
    # Recorremos manualmente dos niveles porque glob con doble ** no
    # distingue la profundidad exacta.
    if not raiz.is_dir():
        return None

    for artista_dir in sorted(raiz.iterdir()):
        if not artista_dir.is_dir():
            continue
        for album_dir in sorted(artista_dir.iterdir()):
            if not album_dir.is_dir():
                continue
            ruta_json = album_dir / ".cd-bandeja.json"
            if not ruta_json.is_file():
                continue
            try:
                estado = cargar(album_dir)
            except (json.JSONDecodeError, OSError, TypeError):
                continue
            if disc_id in estado.discos:
                return album_dir

    return None


# ── Consultas sobre el estado ────────────────────────────────────────────────

def entrada(e: Estado) -> datetime:
    """Fecha de entrada del álbum: la mayor ``entrada`` de sus discos."""
    fechas = [
        datetime.fromisoformat(d["entrada"])
        for d in e.discos.values()
    ]
    return max(fechas)


def completo(e: Estado) -> bool:
    """Indica si el álbum está completamente ripeado y listo para copiar.

    Condiciones necesarias:
    - Está identificado en MusicBrainz.
    - Están presentes todos los discos (medios 1..*medios_total*).
    - Cada disco tiene ``hechas`` == [1..*pistas_total*] y
      ``con_errores`` vacío.
    """
    if not e.identificado:
        return False

    # Todos los medios 1..N deben estar presentes
    medios_presentes = {d["medio"] for d in e.discos.values()}
    if medios_presentes != set(range(1, e.medios_total + 1)):
        return False

    for disco in e.discos.values():
        pistas_total = disco["pistas_total"]
        if disco["con_errores"]:
            return False
        if sorted(disco["hechas"]) != list(range(1, pistas_total + 1)):
            return False

    return True
