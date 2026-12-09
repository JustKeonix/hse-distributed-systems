FROM python:3.15-slim
WORKDIR /app
RUN pip install --no-cache-dir fastapi==0.166.0 uvicorn==0.56.0 "psycopg[binary,pool]==3.3.10"
COPY app.py .
USER nobody
EXPOSE 8080
CMD ["uvicorn", "app:app", "--host", "0.0.0.0", "--port", "8080", "--no-access-log"]
