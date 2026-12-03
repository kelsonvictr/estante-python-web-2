FROM python:3.12-slim

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

CMD ["sh", "-c", "python criar_banco.py && gunicorn --bind 0.0.0.0:${PORT:-5001} app:app"]
