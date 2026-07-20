FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

COPY pyproject.toml README.md ./
COPY support_agent ./support_agent
RUN python -m pip install --no-cache-dir .

RUN useradd --create-home --uid 10001 supportagent \
    && mkdir -p /data \
    && chown -R supportagent:supportagent /data /app

USER supportagent

ENV SUPPORT_CONTROL_DB=/data/support-control.db
EXPOSE 8765

CMD ["support-agent-server", "--host", "0.0.0.0", "--port", "8765"]
