FROM python:3.13-slim-trixie AS fetch
COPY fetch.py /fetch.py
RUN python /fetch.py

FROM python:3.13-slim-trixie
RUN apt-get update && apt-get install -y --no-install-recommends iproute2 ca-certificates \
    && rm -rf /var/lib/apt/lists/*
COPY --from=fetch /out/ /usr/local/bin/
RUN easytier-core --version && easytier-cli --version
RUN pip install --no-cache-dir aiohttp==3.14.5 argon2-cffi==25.1.0
COPY run.py console.py migrate.py /app/easytier/
ENV PYTHONPATH=/app
WORKDIR /data
ENTRYPOINT ["python", "-u", "-P", "-m", "easytier.run"]
