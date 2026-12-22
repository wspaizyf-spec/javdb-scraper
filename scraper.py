#!/usr/bin/env python3
"""Export publicly visible JavDB listing metadata to CSV.

This tool does not bypass login, CAPTCHA, access controls, or anti-bot checks.
"""
import argparse
import csv
import sys
import time
from urllib.parse import urljoin, urlparse

import requests
from bs4 import BeautifulSoup

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/125.0 Safari/537.36"
}


def scrape_page(url, session):
    response = session.get(url, headers=HEADERS, timeout=25)
    response.raise_for_status()
    soup = BeautifulSoup(response.text, "html.parser")
    cards = soup.select(".movie-list .item, .movie-list .movie, .grid .item")
    if not cards:
        cards = soup.select("a[href*='/v/']")
    rows = []
    seen = set()
    for card in cards:
        link = card if card.name == "a" else card.select_one("a[href*='/v/']")
        if not link:
            link = card.select_one("a[href]")
        if not link:
            continue
        href = urljoin(url, link.get("href", ""))
        if "/v/" not in href or href in seen:
            continue
        seen.add(href)
        title_node = card.select_one(".video-title, .title, strong") or link
        title = title_node.get_text(" ", strip=True)
        if not title:
            title = link.get("title", "").strip()
        code_node = card.select_one(".uid, .video-code, .tag")
        code = code_node.get_text(" ", strip=True) if code_node else ""
        img = card.select_one("img")
        cover = ""
        if img:
            cover = img.get("data-src") or img.get("src") or ""
            cover = urljoin(url, cover)
        rows.append({"title": title, "code": code, "url": href, "cover": cover})
    return rows


def main():
    parser = argparse.ArgumentParser(description="Export publicly visible JavDB listing metadata to CSV")
    parser.add_argument("url", nargs="?", default="https://javdb.com/",
                        help="JavDB listing URL (default: https://javdb.com/)")
    parser.add_argument("-o", "--output", default="javdb_results.csv", help="CSV output path")
    parser.add_argument("-p", "--pages", type=int, default=1, help="Number of listing pages to try")
    parser.add_argument("--delay", type=float, default=2.0, help="Delay between pages in seconds")
    args = parser.parse_args()
    if urlparse(args.url).scheme not in ("http", "https"):
        parser.error("URL must start with http:// or https://")
    if "javdb.com" not in (urlparse(args.url).hostname or ""):
        parser.error("Only JavDB URLs are supported")
    session = requests.Session()
    results, seen = [], set()
    current = args.url
    for page in range(max(1, args.pages)):
        try:
            batch = scrape_page(current, session)
        except requests.RequestException as exc:
            print(f"Request failed: {exc}", file=sys.stderr)
            print("If the site displays a CAPTCHA or access restriction, open it in a browser; this tool will not bypass it.", file=sys.stderr)
            return 1
        new_rows = [row for row in batch if row["url"] not in seen]
        for row in new_rows:
            seen.add(row["url"])
            results.append(row)
        print(f"Page {page + 1}: found {len(new_rows)} records")
        if not new_rows:
            break
        # Common pagination convention; user can supply a specific listing URL.
        if page + 1 < args.pages:
            from urllib.parse import parse_qsl, urlencode, urlunparse
            parts = urlparse(args.url)
            query = dict(parse_qsl(parts.query))
            query["page"] = str(page + 2)
            current = urlunparse(parts._replace(query=urlencode(query)))
            time.sleep(max(0, args.delay))
    with open(args.output, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=["title", "code", "url", "cover"])
        writer.writeheader()
        writer.writerows(results)
    print(f"Done. Exported {len(results)} records to {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
