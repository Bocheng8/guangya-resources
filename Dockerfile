FROM python:3.12-slim
LABEL org.opencontainers.image.version="1.0.0" \
      org.opencontainers.image.title="光鸭资源" \
      org.opencontainers.image.description="免注册资源目录、搜索与分享" \
      org.opencontainers.image.source="https://github.com/Bocheng8/guangya-resources"
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
RUN groupadd --gid 10001 guangya \
    && useradd --uid 10001 --gid 10001 --no-create-home --shell /usr/sbin/nologin guangya \
    && mkdir /app /data /cache \
    && chown 10001:10001 /app /data /cache
WORKDIR /app
COPY --chown=10001:10001 docker/app/ /app/
USER 10001:10001
EXPOSE 6575
VOLUME ["/data", "/cache"]
HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:6575/',timeout=3).close()"
ENTRYPOINT ["python", "/app/server.py"]
CMD ["--web", "/app/web", "--data", "/data", "--cache", "/cache", "--bind", "0.0.0.0", "--port", "6575"]
