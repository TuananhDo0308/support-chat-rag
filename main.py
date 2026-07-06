"""
main.py

Combined daily-job entry point for the OptiSigns OptiBot pipeline:
  1. Scrape articles from Zendesk Help Center
  2. Detect changes (new/updated articles)
  3. Upload changed files to Gemini File Search store (delta upload)

Usage:
  python main.py              # Full pipeline: scrape + upload delta
  python main.py --scrape     # Scrape only (no upload)
  python main.py --upload     # Upload all files (no scrape, force re-upload)
"""

import os
import sys
import json
import glob
import argparse

from dotenv import load_dotenv

load_dotenv()

# Import local modules
from scraper import scrape_articles, convert_and_save, OUTPUT_DIR

CONFIG_PATH = ".gemini_config.json"


def get_configured_store_name():
    """Return the Gemini File Search store from env or local generated config."""
    env_store_name = os.getenv("GEMINI_FILE_SEARCH_STORE_NAME")
    if env_store_name:
        return env_store_name

    if os.path.exists(CONFIG_PATH):
        with open(CONFIG_PATH, "r", encoding="utf-8") as f:
            config = json.load(f)
        return config["file_search_store_name"]

    return None


def upload_delta_to_vectorstore(changed_files, all_files=False):
    """
    Upload new/changed markdown files to the existing Gemini File Search store.

    If all_files=True, uploads all .md files (for initial setup or force refresh).
    Otherwise, only uploads the files in changed_files list.
    """
    import time

    from google import genai

    api_key = os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY") or os.getenv("API_KEY")
    if not api_key:
        print("ERROR: GEMINI_API_KEY, GOOGLE_API_KEY, or API_KEY not set. Skipping upload.")
        return False

    client = genai.Client(api_key=api_key)

    store_name = get_configured_store_name()
    if not store_name:
        from upload_to_vectorstore import create_file_search_store, save_config

        print("\n[Upload] No Gemini File Search store found. Creating one...")
        store = create_file_search_store(client)
        store_name = store.name
        save_config(store_name)
        all_files = True

    print(f"\n[Upload] Gemini File Search store: {store_name}")

    if all_files:
        files_to_upload = sorted(glob.glob(os.path.join(OUTPUT_DIR, "*.md")))
        print(f"\n[Upload] Force uploading ALL {len(files_to_upload)} files...")
    else:
        files_to_upload = changed_files
        if not files_to_upload:
            print("\n[Upload] No changed files to upload. Skipping.")
            return True
        print(f"\n[Upload] Uploading {len(files_to_upload)} changed files...")

    from upload_to_vectorstore import estimate_chunk_count

    for index, path in enumerate(files_to_upload, 1):
        print(f"  [{index}/{len(files_to_upload)}] Uploading {path}")
        estimated_chunks = estimate_chunk_count(path)
        print(f"    Estimated chunks: {estimated_chunks}")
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
        while not operation.done:
            time.sleep(5)
            operation = client.operations.get(operation)

    total_estimated_chunks = sum(estimate_chunk_count(path) for path in files_to_upload)
    print("\n[Upload] Gemini File Search upload complete.")
    print(f"[Upload] Uploaded files: {len(files_to_upload)}")
    print(f"[Upload] Estimated embedded chunks: {total_estimated_chunks}")
    return True


def main():
    parser = argparse.ArgumentParser(
        description="OptiBot Daily Job: Scrape OptiSigns Help Center → Upload to Gemini File Search"
    )
    parser.add_argument(
        "--scrape-only",
        action="store_true",
        help="Only scrape articles, do not upload to Gemini File Search",
    )
    parser.add_argument(
        "--upload-all",
        action="store_true",
        help="Force upload ALL files to Gemini File Search (not just delta)",
    )
    args = parser.parse_args()

    print("=" * 60)
    print("OptiBot Daily Job Pipeline")
    print("=" * 60)

    # Step 1: Scrape
    print("\n>>> STEP 1: Scraping articles from OptiSigns Help Center...")
    scrape_result = scrape_articles()
    result = convert_and_save(scrape_result)

    print(f"\nScrape complete: "
          f"{result['added']} added, "
          f"{result['updated']} updated, "
          f"{result['skipped']} unchanged.")

    if args.scrape_only:
        print("\n--scrape-only flag set. Skipping upload.")
        return

    # Step 2: Upload delta
    missing_store = not get_configured_store_name()

    if result["changed_files"] or args.upload_all or missing_store:
        print("\n>>> STEP 2: Uploading to Gemini File Search...")
        success = upload_delta_to_vectorstore(
            result["changed_files"],
            all_files=args.upload_all or missing_store,
        )
        if success:
            print("\nUpload complete!")
        else:
            print("\nUpload failed or skipped.")
            sys.exit(1)
    else:
        print("\n>>> STEP 2: No changes detected. Nothing to upload.")

    print("\n" + "=" * 60)
    print("Pipeline complete!")
    print("=" * 60)


if __name__ == "__main__":
    main()
