# Daily scrape-and-sync job. Runs once and exits.
#
#   docker build -t kbsync .
#   docker run --rm -e API_KEY=... kbsync              # runs main.py
#   docker run --rm -e API_KEY=... kbsync main.py      # same, as in the brief
#   docker run --rm -e API_KEY=... kbsync ask.py "How do I add a YouTube video?"
FROM python:3.14-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

# Dependencies first, so code changes don't invalidate this layer.
COPY requirements.txt .
RUN pip install -r requirements.txt

COPY kbsync/ kbsync/
COPY main.py ask.py ./

# Run unprivileged; the job only needs to write its scrape output.
RUN useradd --create-home --uid 10001 app && mkdir -p data && chown app:app data
USER app

ENTRYPOINT ["python"]
CMD ["main.py"]
