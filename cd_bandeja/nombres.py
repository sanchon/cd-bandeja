"""Nombres seguros para archivos y normalización de títulos de álbumes.

Solo usa la librería estándar y es compatible con Python 3.10, porque el
eslabón nocturno del host (Python 3.10) también importa este módulo.
"""

import re
import unicodedata

# Nombres reservados de Windows que no pueden usarse como nombre de archivo
# (con o sin extensión). Case-insensitive.
_RESERVADOS_WINDOWS = frozenset({
    "CON", "PRN", "AUX", "NUL",
    *(f"COM{n}" for n in range(1, 10)),
    *(f"LPT{n}" for n in range(1, 10)),
})

# Caracteres prohibidos en nombres de archivo de Windows: < > : " / \ | ? *
# Más los caracteres de control (0x00-0x1F).
_RE_PROHIBIDOS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')

# Palabras clave que indican una coletilla de reedición que debe eliminarse
# en la normalización (case-insensitive).
_CLAVES_REEDICION = frozenset({
    "remaster", "deluxe", "edition", "edición",
    "anniversary", "version", "versión", "mono", "stereo",
})

# Expresión regular para encontrar grupos entre paréntesis o corchetes.
_RE_GRUPO = re.compile(r'\([^)]*\)|\[[^]]*\]')


def nombre_seguro(texto: str, max_len: int = 120) -> str:
    """Convierte un texto en un nombre de archivo seguro para Windows y Samba.

    Sustituye los caracteres prohibidos y de control por ``_``, quita los
    puntos y espacios del final, antepone ``_`` a los nombres reservados de
    Windows y trunca a *max_len* caracteres.
    """
    # Sustituir caracteres prohibidos por _
    resultado = _RE_PROHIBIDOS.sub("_", texto)

    # Quitar puntos y espacios del final
    resultado = resultado.rstrip(". ")

    # Si queda vacío, devolver un guion bajo
    if not resultado:
        return "_"

    # Anteponer _ a nombres reservados de Windows (case-insensitive)
    nombre_base = resultado.split(".", 1)[0].upper()
    if nombre_base in _RESERVADOS_WINDOWS:
        resultado = "_" + resultado

    # Truncar a max_len
    if len(resultado) > max_len:
        resultado = resultado[:max_len]

    return resultado


def normalizar(texto: str) -> str:
    """Normaliza un título de álbum o artista para comparaciones difusas.

    Aplica NFKD sin marcas diacríticas, ``casefold``, elimina las coletillas
    de reedición entre paréntesis o corchetes, reduce lo que no sea
    alfanumérico a un solo espacio y recorta los extremos.
    """
    # NFKD: descompone caracteres compuestos (p. ej. é → e + ◌́)
    texto = unicodedata.normalize("NFKD", texto)

    # Eliminar marcas diacríticas (categoría Unicode Mn)
    texto = "".join(c for c in texto if not unicodedata.combining(c))

    # casefold: pliegue de mayúsculas/minúsculas agresivo
    texto = texto.casefold()

    # Quitar grupos (...)/[...] cuyo contenido incluya una clave de reedición
    def _filtrar_grupo(m: re.Match) -> str:
        contenido = m.group(0)[1:-1]  # sin los paréntesis/corchetes
        if any(clave in contenido.casefold() for clave in _CLAVES_REEDICION):
            return ""
        return m.group(0)

    texto = _RE_GRUPO.sub(_filtrar_grupo, texto)

    # Reducir lo que no sea alfanumérico a un espacio
    texto = re.sub(r'[^a-z0-9]+', ' ', texto)

    # Recortar espacios sobrantes
    texto = texto.strip()

    return texto
