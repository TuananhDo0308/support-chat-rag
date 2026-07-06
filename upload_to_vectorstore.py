"""
upload_to_vectorstore.py

Creates a Gemini File Search store, uploads all scraped Markdown articles,
and runs a sanity-check query against the indexed docs.
"""

import glob
import json
import os
import sys
import time

from dotenv import load_dotenv
from google import genai

load_dotenv()

FILE_SEARCH_STORE_DISPLAY_NAME = "optisigns-help-articles"
ARTICLES_DIR = "optisigns_articles"
CONFIG_PATH = ".gemini_config.json"
MODEL = os.getenv("GEMINI_MODEL", "gemini-2.5-flash")
EMBEDDING_MODEL = os.getenv("GEMINI_EMBEDDING_MODEL", "models/gemini-embedding-2")

SYSTEM_PROMPT = """You are OptiBot, the customer-support bot for OptiSigns.com.
- Tone: helpful, factual, concise.
- Only answer using the uploaded docs.
- Max 5 bullet points; else link to the doc.
- Cite up to 3 "Article URL:" lines per reply."""


def get_api_key():
    """Support both Google AI Studio env var names."""
    return os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY") or os.getenv("API_KEY")


def create_client():
    api_key = get_api_key()
    if not api_key:
        print("ERROR: GEMINI_API_KEY or GOOGLE_API_KEY not set. Create a .env file.")
        sys.exit(1)
    return genai.Client(api_key=api_key)


def wait_for_operation(client, operation, label):
    """Poll a Gemini long-running operation until it completes."""
    while not operation.done:
        print(f"  Waiting for {label}...")
        time.sleep(5)
        operation = client.operations.get(operation)
    return operation


def estimate_chunk_count(path, max_tokens_per_chunk=512, max_overlap_tokens=64):
    """Estimate chunks with a simple whitespace-token approximation for logging."""
    with open(path, "r", encoding="utf-8") as f:
        token_count = len(f.read().split())
    if token_count == 0:
        return 0
    stride = max_tokens_per_chunk - max_overlap_tokens
    return max(1, 1 + max(0, token_count - max_tokens_per_chunk + stride - 1) // stride)


def create_file_search_store(client):
    """Create a new Gemini File Search store."""
    store = client.file_search_stores.create(
        config={
            "display_name": FILE_SEARCH_STORE_DISPLAY_NAME,
            "embedding_model": EMBEDDING_MODEL,
        }
    )
    print(f"Created Gemini File Search store: {store.name}")
    return store


def upload_files_to_store(client, store_name, articles_dir):
    """Upload all Markdown files into the Gemini File Search store."""
    md_files = sorted(glob.glob(os.path.join(articles_dir, "*.md")))
    if not md_files:
        print(f"ERROR: No .md files found in {articles_dir}/")
        sys.exit(1)

    print(f"Found {len(md_files)} markdown files to upload.")
    estimated_chunks = sum(estimate_chunk_count(path) for path in md_files)
    print(f"Estimated chunks embedded: {estimated_chunks}")

    for index, path in enumerate(md_files, 1):
        print(f"[{index}/{len(md_files)}] Uploading {path}")
        operation = client.file_search_stores.upload_to_file_search_store(
            file=path,
            file_search_store_name=store_name,
            config={
                "display_name": os.path.basename(path),
                "chunking_config": {
                    "white_space_config": {
                        "max_tokens_per_chunk": 512,
                        "max_overlap_tokens": 64,
                    }
                },
            },
        )
        wait_for_operation(client, operation, os.path.basename(path))

    print(f"Uploaded files: {len(md_files)}")
    print(f"Estimated embedded chunks: {estimated_chunks}")


def save_config(store_name):
    with open(CONFIG_PATH, "w", encoding="utf-8") as f:
        json.dump({"file_search_store_name": store_name}, f, indent=2)
    print(f"Saved Gemini config to {CONFIG_PATH}")


def load_config():
    if not os.path.exists(CONFIG_PATH):
        return None
    with open(CONFIG_PATH, "r", encoding="utf-8") as f:
        return json.load(f)


def ask_with_file_search(client, store_name, question):
    """Ask Gemini with the File Search store attached as a retrieval tool."""
    interaction = client.interactions.create(
        model=MODEL,
        input=f"{SYSTEM_PROMPT}\n\nUser question: {question}",
        tools=[{
            "type": "file_search",
            "file_search_store_names": [store_name],
        }],
    )

    parts = []
    sources = []
    for step in interaction.steps:
        if step.type != "model_output":
            continue
        for content_block in step.content:
            if content_block.type == "text":
                parts.append(content_block.text)
                for annotation in content_block.annotations or []:
                    if annotation.type == "file_citation":
                        sources.append(f"- {annotation.file_name}: {annotation.source}")

    answer = "\n".join(parts).strip()
    if sources:
        answer = f"{answer}\n\nSources:\n" + "\n".join(sources[:3])
    return answer


def sanity_check(client, store_name):
    print("\n" + "=" * 60)
    print("SANITY CHECK: Asking 'How do I add a YouTube video?'")
    print("=" * 60)
    answer = ask_with_file_search(
        client,
        store_name,
        "How do I add a YouTube video?",
    )
    print(f"\nOptiBot Response:\n{answer}")


def main():
    client = create_client()
    print(f"Using Gemini model: {MODEL}")
    print(f"Using embedding model: {EMBEDDING_MODEL}")

    store = create_file_search_store(client)
    upload_files_to_store(client, store.name, ARTICLES_DIR)
    save_config(store.name)
    sanity_check(client, store.name)

    print("\n" + "=" * 60)
    print("DONE!")
    print(f"  File Search Store: {store.name}")
    print("=" * 60)


if __name__ == "__main__":
    main()
