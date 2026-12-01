FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PYTHONUTF8=1
WORKDIR /app
RUN groupadd --system relay && useradd --system --gid relay --no-create-home relay \
    && install -d -o relay -g relay /app/var
COPY desk/ desk/
COPY docs/offline-report.json docs/llm-report.json docs/
USER relay
EXPOSE 8080
STOPSIGNAL SIGINT
HEALTHCHECK --interval=10s --timeout=2s --start-period=5s \
  CMD ["python", "-c", "from urllib.request import urlopen; urlopen('http://127.0.0.1:8080/healthz', timeout=1).close()"]
CMD ["python", "-m", "desk.server", "--host", "0.0.0.0"]
