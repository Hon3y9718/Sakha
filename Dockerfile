# The headless server in a container. Build: docker build -t agentos .
#
# Keys are never in the image. Pass a provider key at run time as an environment variable
# (docker run -e NAME, or an env_file with mode 0600). The app reads a key from the environment;
# it does not read /run/secrets yet, so a Docker secret must be exported to the environment first.

ARG PYTHON_VERSION=3.14
ARG NODE_VERSION=22
ARG UV_VERSION=0.14.0

FROM node:${NODE_VERSION}-slim AS node

# Stage 1: build the wheel exactly as the release job does.
FROM python:${PYTHON_VERSION}-slim AS build
ARG UV_VERSION
COPY --from=node /usr/local/bin/node /usr/local/bin/node
COPY --from=node /usr/local/lib/node_modules /usr/local/lib/node_modules
RUN ln -s ../lib/node_modules/npm/bin/npm-cli.js /usr/local/bin/npm \
    && pip install --no-cache-dir "uv==${UV_VERSION}"
WORKDIR /src
COPY pyproject.toml uv.lock LICENSE Readme.md ./
COPY src ./src
COPY srt-runner ./srt-runner
COPY scripts/stage_runner.py ./scripts/stage_runner.py
RUN python scripts/stage_runner.py \
    && uv build --wheel --out-dir dist \
    && uv export --frozen --no-dev --no-emit-project --output-file dist/requirements.txt

# Stage 2: the runtime image.
FROM python:${PYTHON_VERSION}-slim
ARG APP_USER=agentos
ARG APP_UID=10001
ARG DATA_DIR=/data
ARG PORT=8765
ENV HOME=${DATA_DIR} \
    AGENTOS_HOME=${DATA_DIR}/.agentos \
    PATH=/opt/agentos/bin:/usr/local/bin:/usr/bin:/bin \
    AGENTOS_IN_CONTAINER=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1
RUN apt-get update \
    && apt-get install -y --no-install-recommends bubblewrap socat ripgrep ca-certificates \
    && rm -rf /var/lib/apt/lists/*
COPY --from=node /usr/local/bin/node /usr/local/bin/node
COPY --from=build /src/dist /tmp/dist
RUN python -m venv /opt/agentos \
    && /opt/agentos/bin/pip install --no-cache-dir --require-hashes -r /tmp/dist/requirements.txt \
    && /opt/agentos/bin/pip install --no-cache-dir --no-deps /tmp/dist/*.whl \
    && rm -rf /tmp/dist \
    && /usr/sbin/groupadd --gid ${APP_UID} ${APP_USER} \
    && /usr/sbin/useradd --uid ${APP_UID} --gid ${APP_UID} --home-dir ${DATA_DIR} --no-create-home \
        --shell /usr/sbin/nologin ${APP_USER} \
    && mkdir ${DATA_DIR} \
    && chown ${APP_UID}:${APP_UID} ${DATA_DIR}
COPY --chmod=0755 deploy/docker/entrypoint.sh /usr/local/bin/entrypoint.sh
VOLUME ${DATA_DIR}
WORKDIR ${DATA_DIR}
EXPOSE ${PORT}
USER ${APP_UID}:${APP_UID}
ENTRYPOINT ["/usr/local/bin/entrypoint.sh"]
