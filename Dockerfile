FROM python:3.12-slim
WORKDIR /app
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt \
    && useradd --create-home appuser
COPY playtest ./playtest
USER appuser
CMD ["uvicorn", "playtest.app:create_app", "--factory", "--host", "0.0.0.0", "--port", "8000"]
