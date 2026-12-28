FROM python:3.13-slim
# Security fixes published since the base image was built.
RUN apt-get update && apt-get upgrade -y && apt-get clean
WORKDIR /app
COPY sdk /sdk
COPY backend/requirements.txt .
RUN pip install --no-cache-dir /sdk -r requirements.txt
COPY backend/app ./app
RUN useradd --uid 10001 --no-create-home app
USER 10001
EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--timeout-graceful-shutdown", "3", "--forwarded-allow-ips", "*"]
