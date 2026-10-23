FROM python:3.12-slim
COPY --from=ghcr.io/astral-sh/uv:0.12.17 /uv /bin/uv
WORKDIR /app
RUN apt-get update && apt-get install --no-install-recommends -y libgomp1 \
    && rm -rf /var/lib/apt/lists/*
COPY pyproject.toml uv.lock requirements-ml.txt ./
RUN uv sync --frozen --no-dev --no-install-project \
    && uv pip install --python /app/.venv/bin/python \
       --index-url https://download.pytorch.org/whl/cpu torch==2.14.0 \
    && uv pip install --python /app/.venv/bin/python -r requirements-ml.txt
COPY app ./app
COPY experiments ./experiments
ENV PATH="/app/.venv/bin:$PATH" \
    HF_HUB_OFFLINE=1 \
    TOKENIZERS_PARALLELISM=false
ENTRYPOINT ["python", "-m", "app.ml"]
