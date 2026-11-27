from cd_bandeja.nombres import nombre_seguro, normalizar


def test_prohibidos_windows():
    assert nombre_seguro("AC/DC") == "AC_DC"
    assert nombre_seguro('Live? "Best" <of>|*:') == "Live_ _Best_ _of____"
    assert nombre_seguro("Vol. 1. ") == "Vol. 1"
    assert nombre_seguro("CON") == "_CON"
    assert nombre_seguro("") == "_"
    assert len(nombre_seguro("x" * 300)) == 120


def test_normalizar():
    assert normalizar("Abbey Road (Remastered)") == normalizar("abbey road")
    assert normalizar("Canción [Deluxe Edition]") == "cancion"
    assert normalizar("Héroes del Silencio") == "heroes del silencio"
    assert normalizar("Live (1977)") == "live 1977"  # paréntesis sin coletilla de reedición: se conserva
