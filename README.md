# cd-bandeja — CD en la bandeja

Meter un CD de audio en el grabador USB de srv3 (Samsung SE-208, puerto 3) y que aparezca en Jellyfin, en la biblioteca **«CD en la bandeja»**, como un álbum normal. Diseño: issue [#6](https://github.com/sanchon/microserver/issues/6). Plan: [`docs/superpowers/plans/2026-11-27-cd-bandeja.md`](../docs/superpowers/plans/2026-11-27-cd-bandeja.md).

## Piezas

| Pieza | Qué hace |
|---|---|
| Contenedor `cd-bandeja` (`cd_bandeja/vigilante.py`) | Mira la unidad cada 5 s. Al llegar un CD de audio lo identifica en MusicBrainz (`musicbrainz.py`), ripea pista a pista con cdparanoia (`ripear.py`), codifica a ALAC con etiquetas y portada (`codificar.py`) y avisa a Jellyfin tras cada pista (`jellyfin.py`) |
| Eslabón nocturno `cd_bandeja` ([`procesos-planificados/cd-bandeja/`](../procesos-planificados/cd-bandeja/)) | Copia a Apple Music los álbumes con el favorito de `hugo` y borra los que llevan más de 7 días |
| Monit `cd_bandeja_latido` | Avisa si el vigilante deja de latir (`/opt/dockerapps/cd-bandeja/latido`, cada 30 s desde un hilo propio). El vigilante **para el latido a propósito** si un disco falla por algo que no es la red (permisos, disco lleno…), para que el fallo llegue por correo; vuelve con el siguiente disco bueno |

**Nunca saca el disco de la unidad**, por decisión de Hugo. Hay un test que lo comprueba.

## Dónde queda cada cosa

- Host: `/srv/descargas/cd-bandeja/<Artista>/<Álbum>/` (Jellyfin: `/media/descargas/cd-bandeja`). Fuera de los backups a propósito: es temporal.
- Pistas `NN Título.m4a`, o `D-NN Título.m4a` si el álbum tiene varios discos, más `cover.jpg`.
- `.cd-bandeja.json` (`estado.py`), con el estado por álbum: discos (por disc ID), pistas hechas, pistas con errores, fecha de entrada y si ya se copió a Apple Music.
- `.trabajo/`, en la raíz: WAV y M4A a medias. Jellyfin no lo ve, porque empieza por punto. Cada fichero pasa a su carpeta con `os.replace` cuando está completo.

## Comportamiento

- **Mismo disco otra vez:** no repite lo hecho. Rehace las pistas que faltan o que tenían errores, y su semana vuelve a empezar.
- **Disco sacado a medias:** lo ripeado se queda y al volver a meterlo sigue por donde iba.
- **Disco rayado:** cada pista se lee primero con `cdparanoia -X`. Si falla, se reintenta sin `-X` y la pista queda marcada «con errores». Si tampoco sale, se marca y se pasa a la siguiente. Un álbum con errores no pasa a Apple Music.
- **Disco desconocido:** si MusicBrainz no lo conoce, se usa el CD-Text si lo hay. Si no, se guarda como «CD desconocido (AAAA-MM-DD HH:MM)». Si MusicBrainz no responde, se reintenta cada 60 s y, tras 3 fallos, se sigue como desconocido. Al volver a meterlo se consulta de nuevo y, si ya lo conoce, se rehace con sus datos.
- **Elección de edición:** solo entran las ediciones que contienen ese disc ID. Entre ellas gana primero la de un álbum que ya está en la bandeja (para que los discos de un álbum doble caigan juntos), luego la de menos CD (para no elegir una caja), luego la que tiene portada, y luego el orden de MusicBrainz.
- **CD de datos o DVD:** se ignora y queda una línea «disco ignorado (sin audio)» en el log.
- **Sacarlo y volver a meterlo deprisa** (antes de que el bucle vea la bandeja vacía) también reanuda.
- Al arrancar se vacía `.trabajo/` (restos de una parada a medias).

## Operación

```bash
docker logs -f cd-bandeja                          # «disco detectado …», «pista N/M lista»
cat /srv/descargas/cd-bandeja/*/*/.cd-bandeja.json  # estado de cada álbum
# Tests (no tocan la unidad ni la red):
docker build -q --target test -t cd-bandeja-test cd-bandeja && docker run --rm cd-bandeja-test
# Reconstruir (WUD no la vigila: imagen local):
docker compose build cd-bandeja && docker compose up -d cd-bandeja
```

Permisos: uid 1000 con el grupo `cdrom` (24). Se monta `/dev` entero por los symlinks by-id, y `device_cgroup_rules` solo deja pasar sr (b 11) y sg (c 21). La clave `CD_BANDEJA_JELLYFIN_KEY` está en `.env` (clave de API «cd_bandeja»). No tiene socket de Docker.

## Medidas

Pendiente: se medirá con el primer CD real (tarea 9 del plan).
