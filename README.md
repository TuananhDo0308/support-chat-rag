# OptiBot Mini-Clone

Scrapes OptiSigns Help Center articles into Markdown, uploads them to Google Gemini File Search via API, and runs a daily delta refresh job.

## Setup

```bash
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
cp .env.sample .env
```

Fill `.env`:

```env
GEMINI_API_KEY=your-google-api-key
GEMINI_MODEL=gemini-2.5-flash
GEMINI_EMBEDDING_MODEL=models/gemini-embedding-2
ARTICLE_LIMIT=30
```

`API_KEY=...` is also supported for the Docker deliverable.

## Run Locally

```bash
python scraper.py
python upload_to_vectorstore.py
python main.py
```

`scraper.py` pulls Zendesk Help Center articles through the Zendesk API, converts article bodies to clean Markdown, saves slug-based `.md` files, and stores hashes in `article_hashes.json`. `ARTICLE_LIMIT=30` satisfies the take-home requirement and keeps the first Docker run quick; set a higher value to ingest more.

`upload_to_vectorstore.py` creates a Gemini File Search store, uploads Markdown files through the API, logs uploaded file count and estimated chunk count, saves `.gemini_config.json`, then asks: "How do I add a YouTube video?"

Chunking strategy: Gemini File Search uses whitespace chunks of up to 512 tokens with 64-token overlap. This keeps support-article chunks small enough for precise retrieval while preserving context across step-by-step instructions.

## Docker

```bash
docker buildx build --load -t optibot:latest .
docker run --rm -e API_KEY=your-google-api-key optibot:latest
```

Or with `.env`:

```bash
docker run --rm --env-file .env optibot:latest
```

`main.py` runs once and exits: re-scrape, detect added/updated/skipped by hash, create Gemini File Search store on first run if needed, and upload only changed files after that.

## Daily Job

Daily cron is configured in `.github/workflows/daily-job.yml` at `0 7 * * *`.

Required GitHub secret:

```text
GEMINI_API_KEY
```

Optional secret for reusing an existing Gemini store across scheduled runs:

```text
GEMINI_FILE_SEARCH_STORE_NAME
```

Daily job logs: replace this with the latest successful GitHub Actions run URL after enabling the workflow.

## Screenshot

Sanity-check answer to "How do I add a YouTube video?" with a cited `Article URL`:

![OptiBot YouTube answer](screenshots/youtube-answer.png)
