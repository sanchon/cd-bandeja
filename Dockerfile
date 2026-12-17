# Contenedor "cd-bandeja": vigila la bandeja de CD/DVD, detecta CDs de audio,
# los identifica en MusicBrainz, los ripea a ALAC con cdparanoia + ffmpeg y
# los deja en la biblioteca "CD en la bandeja" de Jellyfin.
# Imagen aparte de microserver-local porque necesita cdparanoia, ffmpeg y
# libdiscid (paquetes de sistema). Local, como vinilo-local: WUD no la vigila.
# Contexto: este repo (~/cd-bandeja en srv3; el compose está en ~/microserver)
#   docker build --target test -t cd-bandeja-test ~/cd-bandeja
#   cd ~/microserver && docker compose build cd-bandeja && docker compose up -d cd-bandeja
FROM python:3.12-slim AS base
# upgrade: los parches de seguridad de Debian llegan antes que la imagen oficial (reconstruir_locales)
RUN apt-get update && apt-get upgrade -y && apt-get install -y --no-install-recommends \
        cdparanoia libdiscid0 libcdio-utils ffmpeg \
    && rm -rf /var/lib/apt/lists/*
COPY requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir --disable-pip-version-check --root-user-action=ignore \
        -r /tmp/requirements.txt

FROM base AS test
RUN pip install --no-cache-dir --disable-pip-version-check --root-user-action=ignore \
        pytest==9.2.0
COPY . /app
WORKDIR /app
CMD ["python", "-m", "pytest", "-q", "/app/tests"]

FROM base AS final
COPY . /app
WORKDIR /app
# Sin -I: en modo aislado python no añade /app a sys.path y no encuentra el
# paquete. La comprobación hace fallar el build si el módulo no se importa.
RUN python -c "import cd_bandeja.vigilante, shazamio"
CMD ["python", "-u", "-m", "cd_bandeja.vigilante"]
