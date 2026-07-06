FROM python:3.12-slim

WORKDIR /app

# Copy requirements and install dependencies
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Copy source code
COPY scraper.py .
COPY upload_to_vectorstore.py .
COPY main.py .

# The daily job: scrape + upload delta
CMD ["python", "-u", "main.py"]
