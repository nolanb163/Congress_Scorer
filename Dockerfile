FROM python:3.13-slim
WORKDIR /app
COPY tracker ./tracker
COPY config.json ./
# Committee roles of past Congresses, which can no longer be downloaded. Copied into data/ if missing there.
COPY data/snapshots ./saved-snapshots
RUN useradd --system app && mkdir -p data/manual site && chown -R app data site
USER app
ENV PYTHONUNBUFFERED=1
CMD ["python", "-m", "tracker", "daily"]
