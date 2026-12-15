FROM python:3.10-slim

ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1

WORKDIR /app

COPY requirements-lock.txt .

RUN pip install --no-cache-dir -r requirements-lock.txt

COPY database/ ./database/
COPY events_service/ ./events_service/

RUN useradd --create-home appuser

USER appuser

EXPOSE 8001

CMD ["python", "-m", "uvicorn", "events_service.main:app", "--host", "0.0.0.0", "--port", "8001"]