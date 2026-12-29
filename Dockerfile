FROM python:3.10-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app
# Dependencies first, against an empty package, so that code changes keep this layer cached.
COPY constraints.txt pyproject.toml ./
RUN mkdir -p src/copilote && touch src/copilote/__init__.py \
    && pip install -c constraints.txt ".[train,ui]" \
    && useradd --uid 10001 --create-home app \
    && mkdir /data && chown app /data

COPY src ./src
RUN pip install --no-deps --force-reinstall .

USER app
# Everything the application writes (databases, model, MLflow runs) lives in /data.
WORKDIR /data
# The API container is read-only: matplotlib (pulled in by shap) caches under /tmp.
ENV COPILOTE_DATA_DIR=/data HOME=/home/app MPLCONFIGDIR=/tmp/matplotlib
EXPOSE 8000
CMD ["uvicorn", "copilote.service.api:create_app", "--factory", "--host", "0.0.0.0", "--port", "8000"]
