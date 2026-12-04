FROM python:3.12-slim-bookworm

# procps: Nextflow measures a task with `ps`. bash, which Nextflow runs task scripts with,
# is already in the base image.
RUN apt-get update \
    && apt-get install -y --no-install-recommends procps \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /opt/metadata-validate
COPY pyproject.toml README.md LICENSE ./
COPY src ./src
# The program has no dependencies. Running it here fails the build if the install is broken.
RUN pip install --no-cache-dir --no-compile . \
    && python -m compileall -q /usr/local/lib/python3.12/site-packages/metadata_validate \
    && metadata-validate --version

COPY entrypoint.sh /usr/local/bin/entrypoint.sh
RUN chmod 755 /usr/local/bin/entrypoint.sh

WORKDIR /
ENTRYPOINT ["/usr/local/bin/entrypoint.sh"]
