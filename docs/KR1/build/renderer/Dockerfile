FROM python:3.11-slim-bookworm
RUN apt-get update && apt-get install -y --no-install-recommends libreoffice-writer poppler-utils fonts-liberation fonts-crosextra-carlito \
    && rm -rf /var/lib/apt/lists/* \
    && pip install --no-cache-dir pdf2image pillow
ENV SAL_USE_VCLPLUGIN=svp
WORKDIR /work
