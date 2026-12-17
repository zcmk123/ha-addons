FROM python:3.13-slim-trixie AS fetch
COPY fetch.py /fetch.py
RUN python /fetch.py

FROM python:3.13-slim-trixie
RUN apt-get update && apt-get install -y --no-install-recommends iproute2 ca-certificates \
    && rm -rf /var/lib/apt/lists/*
COPY --from=fetch /out/ /usr/local/bin/
RUN easytier-core --version && easytier-cli --version
COPY run.py /run.py
WORKDIR /data
ENTRYPOINT ["python", "-u", "/run.py"]
