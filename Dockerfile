FROM python:3.15-slim
RUN pip install --no-cache-dir flask==3.1.3 "psycopg[binary]==3.3.10"
COPY app.py .
EXPOSE 80
CMD ["python", "app.py"]
