FROM python:3.13-slim
WORKDIR /app
COPY tracker ./tracker
COPY config.json ./
RUN useradd --system app && mkdir -p data/manual site && chown -R app data site
USER app
ENV PYTHONUNBUFFERED=1
CMD ["python", "-m", "tracker", "daily"]
