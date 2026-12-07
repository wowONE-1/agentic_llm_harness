FROM python:3.12.8-slim-bookworm
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
COPY services /app/services
COPY client /app/client
RUN install -d -o 0 -g 10002 -m 0750 /control
USER 10002:10002
