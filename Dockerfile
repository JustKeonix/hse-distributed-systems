FROM python:3.15-slim
WORKDIR /app
RUN pip install --no-cache-dir flask==3.1.3 "psycopg[binary]==3.3.10" gunicorn==27.0.1
COPY app.py .
USER nobody
EXPOSE 8080
CMD ["gunicorn", "-b", "0.0.0.0:8080", "--threads", "4", "--no-control-socket", "app:app"]
