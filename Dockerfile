FROM python:3.15-slim
WORKDIR /app
RUN pip install --no-cache-dir flask==3.1.3 granian==2.8.10 urllib3==2.8.1 "psycopg[binary,pool]==3.3.10"
COPY app.py .
USER nobody
EXPOSE 8080
CMD ["granian", "--interface", "wsgi", "--host", "0.0.0.0", "--port", "8080", "app:app"]
