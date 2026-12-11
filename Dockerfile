FROM python:3.12-slim AS builder

WORKDIR /app
COPY pyproject.toml README.md ./
COPY src/ ./src/
RUN pip install --no-cache-dir --prefix=/install .

FROM python:3.12-slim AS runtime

RUN useradd --create-home --shell /bin/bash appuser
WORKDIR /app
COPY --from=builder /install /usr/local
COPY src/ ./src/
COPY evals/ ./evals/

USER appuser
ENV PYTHONUNBUFFERED=1
ENV ENVIRONMENT=production

CMD ["python3", "-m", "expense_guardian.app"]
