# Exact version plus digest, so every build starts from the same bytes.
# Alpine rather than Debian slim: Debian slim has HIGH vulnerabilities with no fix
# available, so it cannot pass our scan. Alpine is also less than half the size.
FROM python:3.14.11-alpine@sha256:9d944bbbe74e157fd2489f44c5217fdf29c5edde90a11f1a99626570ae0ce193 AS base

# Install the Python packages in a separate stage.
FROM base AS packages
COPY requirements.txt ./
RUN pip install --no-cache-dir --no-compile --require-hashes \
    --root-user-action=ignore --target /packages -r requirements.txt

FROM base

# Unbuffered output sends logs to stdout straight away.
ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1

# Install security fixes released after the base image was built. pip is not needed
# at runtime, and it bundles a vulnerable setuptools (CVE-2025-47273).
RUN apk upgrade --no-cache \
    && python -m pip uninstall -y --root-user-action=ignore pip

COPY --from=packages /packages /usr/local/lib/python3.14/site-packages

WORKDIR /app

# Files stay owned by root, so the running app cannot change its own code.
COPY devops-task-board/ ./

# Numeric, so Kubernetes runAsNonRoot can verify it.
USER 10001:10001

EXPOSE 8080

# Python ignores SIGTERM when it is PID 1. app.py shuts down cleanly on SIGINT.
STOPSIGNAL SIGINT

CMD ["python", "app.py"]
