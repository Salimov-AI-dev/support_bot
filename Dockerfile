FROM python:3.12-slim

WORKDIR /app

# Устанавливаем зависимости отдельно, чтобы кэшировать слой
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY bot.py .

CMD ["python", "bot.py"]
