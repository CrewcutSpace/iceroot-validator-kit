FROM python:3.13-alpine
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
COPY iceroot_exporter.py /app/iceroot_exporter.py
USER 65534:65534
EXPOSE 7981
ENTRYPOINT ["python3", "/app/iceroot_exporter.py"]
