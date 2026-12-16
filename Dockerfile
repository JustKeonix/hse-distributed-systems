FROM python:3.15-slim
WORKDIR /app
RUN pip install --no-cache-dir fastapi==0.166.0 granian==2.8.10 "psycopg[binary,pool]==3.3.10" async-batcher==0.3.0
COPY app.py .
USER nobody
EXPOSE 8080
CMD ["granian", "--interface", "asgi", "--host", "0.0.0.0", "--port", "8080", "app:app"]