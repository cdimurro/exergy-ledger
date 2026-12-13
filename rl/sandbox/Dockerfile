# Two episode images from one definition.
#
#   docker build -f rl/sandbox/Dockerfile --target sci-thin -t exergy-rl:sci-thin .
#   docker build -f rl/sandbox/Dockerfile --target sci-full -t exergy-rl:sci-full .
#
# sci-thin carries the scientific stack but *not* the Exergy Ledger package, so
# physics tasks measure the model's own reasoning. sci-full adds the package, the
# CLI, and a read-only copy of the published database, so analyst tasks measure
# tool use and provenance instead.
FROM python:3.12-slim AS base

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

COPY rl/sandbox/requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir -r /tmp/requirements.txt \
    && useradd --create-home --shell /bin/bash analyst \
    && mkdir -p /work /data /opt/rl \
    && chown analyst:analyst /work

COPY rl /opt/rl
RUN pip install --no-cache-dir /opt/rl

WORKDIR /work
USER analyst

# Physics episodes: no ledger package, no ledger database, no network.
FROM base AS sci-thin
ENV EXERGY_RL_IMAGE=sci-thin
CMD ["python", "-c", "import sys; print(sys.version)"]

# Analyst episodes: ledger package plus a read-only database.
FROM base AS sci-full
USER root
COPY --from=base /opt/rl /opt/rl
COPY src /opt/exergy-ledger/src
COPY pyproject.toml LICENSE NOTICE /opt/exergy-ledger/
RUN pip install --no-cache-dir "/opt/exergy-ledger[kernel,fluids]" \
    && mkdir -p /data \
    && chown -R analyst:analyst /data
COPY data/published/exergy_ledger.sqlite /data/exergy_ledger.sqlite
RUN chmod 0444 /data/exergy_ledger.sqlite
USER analyst
ENV EXERGY_RL_IMAGE=sci-full \
    EXERGY_LEDGER_DB=/data/exergy_ledger.sqlite
CMD ["python", "-c", "import exergy_ledger; print(exergy_ledger.__name__)"]
