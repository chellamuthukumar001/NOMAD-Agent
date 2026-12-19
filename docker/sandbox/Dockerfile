# Hardened minimal ephemeral sandbox image for NOMAD untrusted code execution.
# Runtime flags (applied by DockerSandboxRunner):
#   --rm --read-only --network=none --cap-drop=ALL
#   --security-opt=no-new-privileges --pids-limit=64
#   --tmpfs /tmp:rw,noexec,nosuid,size=64m

FROM python:3.12-slim

RUN useradd --create-home --shell /bin/sh --uid 10001 sandbox \
    && mkdir -p /workspace \
    && chown sandbox:sandbox /workspace

WORKDIR /workspace
USER sandbox

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    HOME=/tmp

CMD ["python", "--version"]
