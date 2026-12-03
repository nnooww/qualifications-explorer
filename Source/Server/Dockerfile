FROM python:3.13-slim

WORKDIR /app

# The published release contains the reviewed SQLite catalog and web runtime.
COPY Source/Server/fetch_release.py /tmp/fetch_release.py
RUN python /tmp/fetch_release.py \
    && python -m pip install --no-cache-dir -r requirements-runtime.txt \
    && rm /tmp/fetch_release.py

RUN mkdir -p /app/tmp && chown 10001:10001 /app/tmp
USER 10001:10001

ENV PYTHONDONTWRITEBYTECODE=1 \
    QUALIFICATIONS_HOST=0.0.0.0 \
    PORT=8080
EXPOSE 8080
HEALTHCHECK --interval=30s --timeout=5s --start-period=30s \
    CMD python -c "import os, urllib.request; urllib.request.urlopen('http://127.0.0.1:' + os.environ['PORT'] + '/api/health', timeout=3)" || exit 1
CMD ["python", "web/serve_release.py"]
