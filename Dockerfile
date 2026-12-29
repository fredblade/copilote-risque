FROM python:3.10-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app
COPY constraints.txt pyproject.toml ./
COPY src ./src
RUN pip install -c constraints.txt ".[train,ui]" \
    && useradd --uid 10001 --create-home app \
    && mkdir /data && chown app /data

USER app
# Everything the application writes (databases, model, MLflow runs) lives in /data.
WORKDIR /data
ENV COPILOTE_DATA_DIR=/data HOME=/home/app
EXPOSE 8000
CMD ["uvicorn", "copilote.service.api:create_app", "--factory", "--host", "0.0.0.0", "--port", "8000"]
