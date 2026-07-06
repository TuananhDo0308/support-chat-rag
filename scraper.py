"""
scraper.py

Scrapes articles from the OptiSigns Help Center (Zendesk) via their public API.
Converts HTML article bodies to clean Markdown files with YAML frontmatter.
Supports change detection via content hashing to enable incremental updates.
"""

import os
import re
import json
import time
import hashlib
import http.client
import urllib.request
import urllib.parse
import urllib.error
from html.parser import HTMLParser

# Target support center domain
BASE_URL = "https://support.optisigns.com"
LOCALE = "en-us"
OUTPUT_DIR = "optisigns_articles"
HASH_FILE = "article_hashes.json"
ARTICLE_LIMIT = int(os.getenv("ARTICLE_LIMIT", "30"))


class HTMLToMarkdown(HTMLParser):
    """Converts HTML to clean Markdown using Python's built-in html.parser."""

    def __init__(self):
        super().__init__()
        self.result = []
        self.current_tag = []
        self.list_info = []  # stack of tuples: (list_type, index)
        self.pre_formatted = False
        self.href = None

    def handle_starttag(self, tag, attrs):
        attrs_dict = dict(attrs)
        self.current_tag.append(tag)

        if tag in ("h1", "h2", "h3", "h4", "h5", "h6"):
            level = int(tag[1])
            self.result.append("\n\n" + "#" * level + " ")
        elif tag == "p":
            self.result.append("\n\n")
        elif tag == "br":
            self.result.append("\n")
        elif tag in ("strong", "b"):
            self.result.append("**")
        elif tag in ("em", "i"):
            self.result.append("*")
        elif tag == "a":
            self.href = attrs_dict.get("href", "")
            self.result.append("[")
        elif tag == "img":
            src = attrs_dict.get("src", "")
            alt = attrs_dict.get("alt", "")
            self.result.append(f"![{alt}]({src})")
        elif tag in ("ul", "ol"):
            self.list_info.append((tag, 1))
            self.result.append("\n")
        elif tag == "li":
            indent = "  " * (len(self.list_info) - 1) if self.list_info else ""
            if self.list_info:
                list_type, idx = self.list_info[-1]
                if list_type == "ol":
                    self.result.append(f"\n{indent}{idx}. ")
                    self.list_info[-1] = (list_type, idx + 1)
                else:
                    self.result.append(f"\n{indent}- ")
            else:
                self.result.append("\n- ")
        elif tag == "pre":
            self.pre_formatted = True
            self.result.append("\n\n```\n")
        elif tag == "code":
            if not self.pre_formatted:
                self.result.append("`")

    def handle_endtag(self, tag):
        if self.current_tag and self.current_tag[-1] == tag:
            self.current_tag.pop()

        if tag in ("h1", "h2", "h3", "h4", "h5", "h6"):
            self.result.append("\n\n")
        elif tag == "p":
            self.result.append("\n\n")
        elif tag in ("strong", "b"):
            self.result.append("**")
        elif tag in ("em", "i"):
            self.result.append("*")
        elif tag == "a":
            self.result.append(f"]({self.href})")
            self.href = None
        elif tag in ("ul", "ol"):
            if self.list_info:
                self.list_info.pop()
            self.result.append("\n")
        elif tag == "pre":
            self.pre_formatted = False
            self.result.append("\n```\n\n")
        elif tag == "code":
            if not self.pre_formatted:
                self.result.append("`")

    def handle_data(self, data):
        if self.pre_formatted:
            self.result.append(data)
        else:
            text = re.sub(r"\s+", " ", data)
            if text == " ":
                if self.result and self.result[-1].endswith((" ", "\n")):
                    return
            self.result.append(text)

    def get_markdown(self):
        markdown = "".join(self.result)
        markdown = re.sub(r"\n{3,}", "\n\n", markdown)
        return markdown.strip()


def fetch_json(url, retries=3):
    """Fetch JSON from a URL with custom user-agent."""
    print(f"  Fetching: {url}")
    headers = {
        "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
    }
    last_error = None
    for attempt in range(1, retries + 1):
        try:
            req = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(req, timeout=60) as response:
                return json.loads(response.read().decode("utf-8"))
        except (http.client.IncompleteRead, urllib.error.URLError, TimeoutError) as exc:
            last_error = exc
            if attempt == retries:
                break
            wait_seconds = attempt * 3
            print(f"  Fetch failed ({exc}); retrying in {wait_seconds}s...")
            time.sleep(wait_seconds)
    raise last_error


def load_hashes():
    """Load previously computed content hashes from disk."""
    if os.path.exists(HASH_FILE):
        with open(HASH_FILE, "r") as f:
            return json.load(f)
    return {}


def save_hashes(hashes):
    """Save content hashes to disk."""
    with open(HASH_FILE, "w") as f:
        json.dump(hashes, f, indent=2)


def compute_hash(content):
    """Compute SHA-256 hash of content string."""
    return hashlib.sha256(content.encode("utf-8")).hexdigest()


def scrape_articles(limit=ARTICLE_LIMIT):
    """
    Scrape articles from the OptiSigns Help Center via Zendesk API.

    Returns a dict with:
        - categories_map: {id: name}
        - sections_map: {id: (name, category_id)}
        - articles: list of article dicts from the API
    """
    print("\n[1/3] Fetching categories...")
    categories_map = {}
    next_url = f"{BASE_URL}/api/v2/help_center/{LOCALE}/categories.json?per_page=100"
    while next_url:
        data = fetch_json(next_url)
        for c in data.get("categories", []):
            categories_map[c["id"]] = c["name"]
        next_url = data.get("next_page")
    print(f"  Loaded {len(categories_map)} categories.")

    print("\n[2/3] Fetching sections...")
    sections_map = {}
    next_url = f"{BASE_URL}/api/v2/help_center/{LOCALE}/sections.json?per_page=100"
    while next_url:
        data = fetch_json(next_url)
        for s in data.get("sections", []):
            sections_map[s["id"]] = (s["name"], s["category_id"])
        next_url = data.get("next_page")
    print(f"  Loaded {len(sections_map)} sections.")

    print("\n[3/3] Fetching articles...")
    articles = []
    next_url = f"{BASE_URL}/api/v2/help_center/{LOCALE}/articles.json?per_page=100"
    while next_url:
        data = fetch_json(next_url)
        page_articles = data.get("articles", [])
        if not page_articles:
            break
        articles.extend(page_articles)
        if limit and len(articles) >= limit:
            articles = articles[:limit]
            break
        next_url = data.get("next_page")
    print(f"  Fetched {len(articles)} articles total.")

    return {
        "categories_map": categories_map,
        "sections_map": sections_map,
        "articles": articles,
    }


def convert_and_save(scrape_result):
    """
    Convert articles to Markdown and save to disk.
    Uses content hashing for change detection.

    Returns a dict with counts:
        - added: number of new articles
        - updated: number of changed articles
        - skipped: number of unchanged articles
        - total: total number of articles processed
        - changed_files: list of file paths that were added/updated
    """
    os.makedirs(OUTPUT_DIR, exist_ok=True)

    categories_map = scrape_result["categories_map"]
    sections_map = scrape_result["sections_map"]
    articles = scrape_result["articles"]

    old_hashes = load_hashes()
    new_hashes = {}

    added = 0
    updated = 0
    skipped = 0
    changed_files = []

    for article in articles:
        if not article.get("body"):
            continue

        title = article.get("title", "Untitled")
        html_url = article.get("html_url", "")
        section_id = article.get("section_id")
        created_at = article.get("created_at", "")
        article_id = str(article.get("id", ""))

        # Resolve category & section names
        section_name = "Unknown"
        category_name = "Unknown"
        if section_id in sections_map:
            section_name, cat_id = sections_map[section_id]
            if cat_id in categories_map:
                category_name = categories_map[cat_id]

        # Extract slug from Zendesk URL
        parsed_url = urllib.parse.urlparse(html_url)
        path_parts = parsed_url.path.strip("/").split("/")
        slug = path_parts[-1] if path_parts else f"article_{article_id}"

        # Convert HTML to Markdown
        parser = HTMLToMarkdown()
        parser.feed(article["body"])
        markdown_body = parser.get_markdown()

        # Format the markdown file with frontmatter metadata
        file_content = f"""---
title: {title}
url: {html_url}
category: {category_name}
section: {section_name}
created_at: {created_at}
---

# {title}

{markdown_body}
"""

        # Change detection via content hash
        content_hash = compute_hash(file_content)
        new_hashes[article_id] = content_hash

        file_path = os.path.join(OUTPUT_DIR, f"{slug}.md")

        if article_id in old_hashes and old_hashes[article_id] == content_hash:
            skipped += 1
            continue

        if article_id in old_hashes:
            updated += 1
            print(f"  Updated: {file_path}")
        else:
            added += 1
            print(f"  Added:   {file_path}")

        with open(file_path, "w", encoding="utf-8") as f:
            f.write(file_content)
        changed_files.append(file_path)

    # Save new hashes
    save_hashes(new_hashes)

    result = {
        "added": added,
        "updated": updated,
        "skipped": skipped,
        "total": added + updated + skipped,
        "changed_files": changed_files,
    }

    print(f"\n  Results: added={added}, updated={updated}, skipped={skipped}, total={result['total']}")
    return result


def main():
    """Run the scraper standalone."""
    print("=" * 60)
    print("OptiSigns Help Center Scraper")
    print("=" * 60)

    scrape_result = scrape_articles()
    result = convert_and_save(scrape_result)

    print(f"\nDone! {result['total']} articles processed "
          f"({result['added']} new, {result['updated']} updated, {result['skipped']} unchanged).")


if __name__ == "__main__":
    main()
