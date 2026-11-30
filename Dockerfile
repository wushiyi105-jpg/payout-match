FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_LINK_MODE=copy \
    UV_PROJECT_ENVIRONMENT=/app/.venv

WORKDIR /app
RUN pip install --no-cache-dir "uv==0.13.10"

COPY pyproject.toml uv.lock README.md ./
COPY payout_match ./payout_match
COPY templates ./templates
COPY static ./static
COPY migrations ./migrations
COPY alembic.ini ./
COPY prompts ./prompts
COPY examples ./examples

RUN uv sync --locked --no-dev && mkdir -p /app/data

EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=3s --start-period=15s --retries=3 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=2)"

CMD ["/app/.venv/bin/python", "-m", "payout_match", "web", "--host", "0.0.0.0", "--port", "8000"]
