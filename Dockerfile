FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    REDITTY_VOICES=/app/voices \
    REDITTY_DATA=/data

WORKDIR /app

# build tools only for packages without a wheel for this platform (e.g. pyworld on arm)
RUN apt-get update \
 && apt-get install -y --no-install-recommends build-essential \
 && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .
RUN python -m redity.download_voice

VOLUME /data
EXPOSE 8000
CMD ["uvicorn", "redity.app:app", "--host", "0.0.0.0", "--port", "8000"]
