###############################################################################
# Stage 1 — builder: install Python dependencies into a virtualenv
###############################################################################
FROM python:3.11-slim AS builder

WORKDIR /build

# System deps needed for compiling some wheels (e.g. aiosqlite, cffi).
RUN apt-get update && \
    apt-get install -y --no-install-recommends gcc libffi-dev && \
    rm -rf /var/lib/apt/lists/*

COPY pyproject.toml README.md ./
COPY core/         core/
COPY execution/    execution/
COPY strategies/   strategies/
COPY monitoring/   monitoring/
COPY utils/        utils/
COPY agency/       agency/
COPY agent.py      main.py ./

RUN python -m venv /opt/venv && \
    /opt/venv/bin/pip install --no-cache-dir --upgrade pip && \
    /opt/venv/bin/pip install --no-cache-dir .

###############################################################################
# Stage 2 — runner: slim image with only the installed package
###############################################################################
FROM python:3.11-slim AS runner

# Create a non-root user for runtime.
RUN groupadd --gid 1000 agent && \
    useradd --uid 1000 --gid agent --create-home agent

WORKDIR /app

# Copy the pre-built virtualenv from the builder stage.
COPY --from=builder /opt/venv /opt/venv

# Copy application source.
COPY --from=builder /build/ /app/

# Ensure the data directory exists for SQLite persistence.
RUN mkdir -p /app/data && chown -R agent:agent /app

ENV PATH="/opt/venv/bin:$PATH" \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1

USER agent

# Health check — hit the Gamma API to verify outbound connectivity.
HEALTHCHECK --interval=60s --timeout=10s --start-period=30s --retries=3 \
    CMD python -c "import httpx; r = httpx.get('https://gamma-api.polymarket.com/markets?limit=1', timeout=8); exit(0 if r.is_success else 1)"

ENTRYPOINT ["python", "main.py"]
CMD ["run"]
