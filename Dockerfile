# The newest 3.14, with its security fixes, each time the image is built. The tests of the image
# run before it is published.
FROM python:3.14-slim-trixie

# Everything written goes to the one mounted folder, even temporary files.
ENV PYTHONDONTWRITEBYTECODE=1 \
    TMPDIR=/data \
    TOURTAPE_DATA=/data \
    TOURTAPE_HOST=0.0.0.0 \
    TOURTAPE_PORT=8788
WORKDIR /app

RUN --mount=type=bind,source=requirements.txt,target=/requirements.txt \
    TMPDIR=/tmp pip install --no-cache-dir --disable-pip-version-check --root-user-action=ignore \
        --require-hashes --only-binary=:all: -r /requirements.txt

COPY LICENSE ./
COPY tourtape tourtape
# Fails if something has no licence.
RUN --mount=type=bind,target=/source \
    python /source/licences/collect.py > LICENCES.txt \
    && python -m compileall -q tourtape \
    && install -d -o 99 -g 100 /data

# Shown in the sidebar and under Settings, About.
ARG COMMIT=""
# How many changes it has since the release of its number. None for that release itself.
ARG CHANGES=""
ENV TOURTAPE_COMMIT=$COMMIT TOURTAPE_CHANGES=$CHANGES

# Nobody and users, who own the files of containers on Unraid. Any other user works as well.
USER 99:100
EXPOSE 8788
HEALTHCHECK --interval=1m --timeout=10s --start-period=1m --start-interval=1s CMD ["python", "-c", "import os, urllib.request as web; web.urlopen(f'http://127.0.0.1:{os.environ[\"TOURTAPE_PORT\"]}/sign-in', timeout=8)"]
ENTRYPOINT ["python", "-m", "tourtape"]

LABEL org.opencontainers.image.title="Tourtape" \
      org.opencontainers.image.description="Keeps one playlist per tour of the artists in your music library" \
      org.opencontainers.image.source="https://github.com/sephirothx/tourtape" \
      org.opencontainers.image.licenses="GPL-3.0-only"
