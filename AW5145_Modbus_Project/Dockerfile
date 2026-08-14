FROM python:3.11-slim
WORKDIR /app
RUN pip install --no-cache-dir pymodbus pandas flask apscheduler flask-cors
COPY . .
EXPOSE 10000
CMD ["python", "app.py"]
