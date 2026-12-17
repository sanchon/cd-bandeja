# cd-bandeja — CD en la bandeja

Meter un CD de audio en el grabador USB de srv3 (Samsung SE-208, puerto 3) y que aparezca en Jellyfin, en la biblioteca **«CD en la bandeja»**, como un álbum normal. Diseño: issue [#6](https://github.com/sanchon/microserver/issues/6) del repo `microserver`.

**Dónde vive:** este repo se clona en `~/cd-bandeja` de srv3 y el compose del repo `microserver` construye desde ahí (`build.context: /home/hugo/cd-bandeja`). El servicio, el eslabón nocturno, el check de Monit y el servicio `musica-alac` (que reutiliza la imagen y el módulo `nombres.py`) viven en `microserver`.

## Piezas

| Pieza | Qué hace |
|---|---|
| Contenedor `cd-bandeja` (`cd_bandeja/vigilante.py`) | Mira la unidad cada 5 s. Al llegar un CD de audio lo identifica en MusicBrainz (`musicbrainz.py`), ripea pista a pista con cdparanoia (`ripear.py`) verificando con AccurateRip (`accuraterip.py`), codifica a ALAC con etiquetas y portada (`codificar.py`) y avisa a Jellyfin tras cada pista (`jellyfin.py`) |
| Eslabón nocturno `cd_bandeja` ([`procesos-planificados/cd-bandeja/`](https://github.com/sanchon/microserver/tree/main/procesos-planificados/cd-bandeja) del repo `microserver`) | Copia a Apple Music los álbumes con el favorito de `hugo` y borra los que llevan más de 7 días |
| Monit `cd_bandeja_latido` | Avisa si el vigilante deja de latir (`/opt/dockerapps/cd-bandeja/latido`, cada 30 s desde un hilo propio). El vigilante **para el latido a propósito** si un disco falla por algo que no es la red (permisos, disco lleno…), para que el fallo llegue por correo; vuelve con el siguiente disco bueno |

**Al terminar un disco abre la bandeja** (también si alguna pista salió con errores: para reintentarla basta con volver a meterlo; un disco ya completo se abre enseguida). No la abre si el disco se retira a medias ni si falla MusicBrainz. Antes de abrir desbloquea la puerta (`CDROM_LOCKDOOR`): sin eso el SE-208 rechazaba la orden y la bandeja no se abría (2026-11-28). Hugo lo pidió el 2026-11-28; el diseño original de la issue #6 decía lo contrario.

## Dónde queda cada cosa

- Host: `/srv/descargas/cd-bandeja/<Artista>/<Álbum>/` (Jellyfin: `/media/descargas/cd-bandeja`). Fuera de los backups a propósito: es temporal.
- Pistas `NN Título.m4a`, o `D-NN Título.m4a` si el álbum tiene varios discos, más `cover.jpg`.
- `.cd-bandeja.json` (`estado.py`), con el estado por álbum: discos (por disc ID), pistas hechas, pistas con errores, fecha de entrada y si ya se copió a Apple Music.
- `.trabajo/`, en la raíz: WAV y M4A a medias. Jellyfin no lo ve, porque empieza por punto. Cada fichero pasa a su carpeta con `os.replace` cuando está completo.

## Comportamiento

- **Mismo disco otra vez:** no repite lo hecho. Rehace las pistas que faltan o que tenían errores, y su semana vuelve a empezar.
- **Disco sacado a medias:** lo ripeado se queda y al volver a meterlo sigue por donde iba.
- **Lectura verificada (AccurateRip):** si AccurateRip conoce el disco, cada pista se lee primero deprisa y sin paranoia (`cdparanoia -Z`) y se compara su huella con las de otros ripeos; si coincide, la pista es exacta («verificada con AccurateRip» en el log). Si no coincide, o AccurateRip no conoce el disco, se lee con paranoia completa como abajo. Hugo eligió esto el 2026-11-28 frente a «siempre paranoia» (el doble de lento) y «siempre `-Z`» (un rayón pasaría sin aviso).
- **Tirada que AccurateRip no tiene:** si una pista sale limpia con paranoia y aun así no coincide, AccurateRip conoce el disco pero no esa tirada (pasó con «The Best of Sade»); el resto del disco se lee directamente con paranoia, sin la lectura rápida previa.
- **Desfase de la unidad:** toda lectura va corregida con `CD_BANDEJA_DESFASE` (+6 muestras en el SE-208DB, de DriveOffsets.bin de AccurateRip; comprobado con un CD real). Si se cambia de unidad, hay que cambiarlo en el compose o no coincidirá ninguna huella. La última pista se lee sin `-O` y se desplaza dentro del WAV: con `-O` la unidad intenta leer fuera del disco y se queda golpeando (pasó el 2026-11-28).
- **Disco rayado:** sin huella que coincida, cada pista se lee con `cdparanoia -X`. Si falla, se reintenta sin `-X` y la pista queda marcada «con errores». Si tampoco sale, se marca y se pasa a la siguiente. Un álbum con errores no pasa a Apple Music.
- **Escuchar mientras se ripea:** Jellyfin prepara la cola al darle al play y no la amplía sola. Tras cada pista, el vigilante busca las sesiones (con control remoto) que están escuchando ese álbum y les añade al final (`PlayLast`, por disco y pista) **todas las pistas ya ripeadas del álbum que no estén en su cola**, no solo la nueva: así se completa aunque se le diera al play a una sola pista o un aviso anterior no llegara (Hugo lo pidió el 2026-11-28). Va en un hilo aparte para no frenar el ripeo, y con candado para que dos hilos no añadan dos veces lo mismo. Si se quita a mano una pista de la cola, vuelve con la siguiente que se ripee.
- **Letras:** tras cada pista se busca su letra en LrcLib (`letras.py`, la misma fuente que el complemento «Lyrics» de Jellyfin) y se guarda al lado, `NN Título.lrc` si está sincronizada o `.txt` si solo hay texto, antes de avisar a Jellyfin. El complemento solo busca letras en su tarea programada, así que sin esto no salían hasta horas después. Las instrumentales y las que LrcLib no tiene se quedan sin letra. A Apple Music no llegan (solo se copian los `.m4a`).
- **Disco que MusicBrainz no conoce por su disc ID → Shazam** (`shazam.py`, shazamio, la misma API no oficial que el vinilo): se leen 12 s del centro de las 3 primeras pistas y se buscan en MusicBrainz los álbumes que dice Shazam, del más repetido al menos; vale la primera edición en CD con el mismo número de pistas y las mismas duraciones que la TOC (±3 s cada una). En un recopilatorio Shazam suele dar el álbum original de cada canción (con «The Best of Sade» dio «Diamond Life» dos veces): por eso manda la TOC y no el voto. Si nada encaja, cada pista se reconoce al ripearla (título y artista) y el álbum sigue como desconocido. Hugo lo pidió el 2026-11-28.
- **Disco desconocido:** si ni MusicBrainz ni Shazam lo identifican, se usa el CD-Text si lo hay. Si no, se guarda como «CD desconocido (AAAA-MM-DD HH:MM)». Si MusicBrainz no responde, se reintenta cada 60 s y, tras 3 fallos, se sigue como desconocido. Al volver a meterlo se consulta de nuevo y, si ya lo conoce, se rehace con sus datos.
- **Elección de edición:** solo entran las ediciones que contienen ese disc ID. Entre ellas gana primero la de un álbum que ya está en la bandeja (para que los discos de un álbum doble caigan juntos), luego la de menos CD (para no elegir una caja), luego la que tiene portada, y luego el orden de MusicBrainz.
- **CD de datos o DVD:** se ignora y queda una línea «disco ignorado (sin audio)» en el log.
- **Sacarlo y volver a meterlo deprisa** (antes de que el bucle vea la bandeja vacía) también reanuda.
- Al arrancar se vacía `.trabajo/` (restos de una parada a medias).

## Operación

La imagen (`cd-bandeja-local`) la reconstruye cada domingo el eslabón `reconstruir_locales`
(`procesos-planificados/reconstruir-locales/` de `microserver`), que no la toca mientras ripea;
aplaza también si este repo tiene cambios sin commit.

```bash
docker logs -f cd-bandeja                          # «disco detectado …», «pista N/M lista»
cat /srv/descargas/cd-bandeja/*/*/.cd-bandeja.json  # estado de cada álbum
# Tests (no tocan la unidad ni la red):
docker build -q --target test -t cd-bandeja-test ~/cd-bandeja && docker run --rm cd-bandeja-test
# Reconstruir a mano (WUD no la vigila: imagen local), desde ~/microserver:
docker compose build cd-bandeja && docker compose up -d cd-bandeja
```

Permisos: uid 1000 con el grupo `cdrom` (24). Se monta `/dev` entero por los symlinks by-id, y `device_cgroup_rules` solo deja pasar sr (b 11) y sg (c 21). Opciones de la biblioteca en Jellyfin (fuera del repo; ponerlas si se vuelve a crear): letras con el buscador «Lyrics» y «Guardar letras junto a los medios» activado, para que lea los `.lrc`/`.txt` del vigilante. La clave `CD_BANDEJA_JELLYFIN_KEY` está en `.env` (clave de API «cd_bandeja»). No tiene socket de Docker.

## Medidas (2026-11-28, Sade «Lovers Rock», 11 pistas, 44 min)

| | Paranoia completa | Rápida verificada (AccurateRip) |
|---|---|---|
| Velocidad de lectura | ~2,1× | ~4,5× (máximo de la unidad; pedirle 24× no cambia nada) |
| Pista 1 (4:35) lista | ~2 min 30 s | 70 s |
| Disco entero (44 min) | ~20–25 min (estimado) | 8 min 24 s, las 11 verificadas |
| Sade «Love Deluxe» (9 pistas, 47 min) | | 4 min 39 s, las 9 verificadas |
| CPU | casi nada en reposo (~2 s de CPU en 3,5 h); la huella cuesta ~5 s de un núcleo por pista | |

- Jellyfin muestra cada pista unos segundos después de que esté lista (refresco de la biblioteca tras cada pista).
- El SE-208 se alimenta solo del USB: el 2026-11-28 se desconectó varias veces seguidas al arrancar el motor antes de quedarse estable.

## Problemas conocidos

- **Biblioteca creada por la API sin vigilancia de carpetas:** Jellyfin no vigiló `/media/descargas/cd-bandeja` (e ignoró los avisos `Media/Updated`) hasta lanzar el «Escanear todas las bibliotecas». Si se vuelve a crear la biblioteca, lanzarlo después.
- **Álbum que sale como carpeta:** la carpeta del álbum se crea antes que su primera pista, y con el aviso `Media/Updated` Jellyfin la dejaba como «Folder» (no como álbum) y no recogía todas las pistas. Por eso el vigilante pide tras cada pista un refresco recursivo de la biblioteca (`jellyfin.py`).
- **La web de Jellyfin no refresca la página del álbum abierta desde la biblioteca:** mientras se ripea, la página del álbum a la que se llega por «CD en la bandeja» se queda con las pistas que tenía (se vio con una sola de 17), aunque el servidor ya las tiene todas. Por «Recientes» sí salen todas y las nuevas llegan igual a la cola. Es la caché de la app web: ni el refresco de la biblioteca ni mandarle al navegador que abra el álbum (`/Sessions/{id}/Viewing`) la actualizan. Recargar la página corta el audio, así que mejor recargar cuando termine el disco.
- **MusicBrainz responde a menudo 503** (saturado): cada petición se reintenta hasta 4 veces (3, 6 y 9 s), y la consulta del disco además cada 60 s.
