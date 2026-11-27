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


def test_normalizar_alfabetos_no_latinos():
    # Sin esto, dos álbumes en cirílico o japonés normalizarían a "" y se
    # tomarían por duplicados entre sí.
    assert normalizar("Мумий Тролль") == "мумии тролль"  # NFKD quita el breve de й, como las tildes
    assert normalizar("Mø") != normalizar("M")


def test_normalizar_coletilla_como_palabra():
    # "mono" dentro de "Monolith" no es una coletilla de reedición.
    assert normalizar("Live (Monolith)") == "live monolith"


def test_truncado_no_deja_punto_final():
    assert not nombre_seguro("a" * 119 + ". b").endswith((".", " "))


def test_normalizar_coletilla_tras_guion():
    assert normalizar("Abbey Road - Remastered 2009") == normalizar("Abbey Road")
    assert normalizar("Live - Deluxe Edition") == "live"
    assert normalizar("Rock - Paper") == "rock paper"   # un guion sin coletilla se conserva
