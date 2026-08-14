FROM python:3.11-slim

WORKDIR /app

# Install required tools
RUN pip install --no-cache-dir pymodbus pandas flask

# Copy everything from current project folder to container
COPY . .

# Run the UI layout on port 5000
EXPOSE 5000

# Execute app
CMD ["python", "app.py"]
