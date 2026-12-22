#!/usr/bin/env python3
"""Export publicly visible JavDB listing metadata to an Excel workbook with embedded cover images.

This tool does not bypass login, CAPTCHA, access controls, or anti-bot checks.
"""
import argparse
import io
import sys
import time
from urllib.parse import urljoin, urlparse

import requests
from bs4 import BeautifulSoup
from openpyxl import Workbook
from openpyxl.drawing.image import Image as XLImage
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from PIL import Image as PILImage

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
    rows, seen = [], set()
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
        title = title_node.get_text(" ", strip=True) or link.get("title", "").strip()
        code_node = card.select_one(".uid, .video-code, .tag")
        code = code_node.get_text(" ", strip=True) if code_node else ""
        img = card.select_one("img")
        cover = ""
        if img:
            cover = img.get("data-src") or img.get("data-original") or img.get("src") or ""
            cover = urljoin(url, cover)
        rows.append({"title": title, "code": code, "url": href, "cover": cover})
    return rows


def save_xlsx(rows, output, session):
    wb = Workbook()
    ws = wb.active
    ws.title = "JavDB"
    headers = ["封面", "标题", "番号/代码", "详情链接", "图片链接"]
    ws.append(headers)
    ws.freeze_panes = "A2"
    ws.auto_filter.ref = f"A1:E{len(rows) + 1}"
    for cell in ws[1]:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="263B53")
        cell.alignment = Alignment(horizontal="center", vertical="center")
    ws.row_dimensions[1].height = 24
    widths = {"A": 18, "B": 42, "C": 20, "D": 55, "E": 55}
    for col, width in widths.items():
        ws.column_dimensions[col].width = width

    for index, item in enumerate(rows, start=2):
        ws.cell(index, 2, item["title"])
        ws.cell(index, 3, item["code"])
        ws.cell(index, 4, item["url"])
        ws.cell(index, 5, item["cover"])
        for col in range(2, 6):
            ws.cell(index, col).alignment = Alignment(vertical="center", wrap_text=True)
        ws.row_dimensions[index].height = 92
        if item["cover"]:
            try:
                response = session.get(item["cover"], headers=HEADERS, timeout=20)
                response.raise_for_status()
                image_data = io.BytesIO(response.content)
                with PILImage.open(image_data) as check:
                    check.verify()
                image_data.seek(0)
                picture = XLImage(image_data)
                picture.width = 105
                picture.height = 82
                ws.add_image(picture, f"A{index}")
            except Exception as exc:
                print(f"Cover skipped for row {index}: {exc}", file=sys.stderr)
    wb.save(output)


def main():
    parser = argparse.ArgumentParser(description="Export JavDB listing metadata and embedded cover images to Excel")
    parser.add_argument("url", nargs="?", default="https://javdb.com/",
                        help="JavDB listing URL (default: https://javdb.com/)")
    parser.add_argument("-o", "--output", default="JavDB_results.xlsx", help="Excel output path (.xlsx)")
    parser.add_argument("-p", "--pages", type=int, default=1, help="Number of listing pages to try")
    parser.add_argument("--delay", type=float, default=2.0, help="Delay between pages in seconds")
    args = parser.parse_args()
    if urlparse(args.url).scheme not in ("http", "https"):
        parser.error("URL must start with http:// or https://")
    if "javdb.com" not in (urlparse(args.url).hostname or ""):
        parser.error("Only JavDB URLs are supported")
    if not args.output.lower().endswith(".xlsx"):
        parser.error("Output must use the .xlsx extension")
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
        if page + 1 < args.pages:
            from urllib.parse import parse_qsl, urlencode, urlunparse
            parts = urlparse(args.url)
            query = dict(parse_qsl(parts.query))
            query["page"] = str(page + 2)
            current = urlunparse(parts._replace(query=urlencode(query)))
            time.sleep(max(0, args.delay))
    try:
        save_xlsx(results, args.output, session)
    except Exception as exc:
        print(f"Could not save Excel workbook: {exc}", file=sys.stderr)
        return 1
    print(f"Done. Exported {len(results)} records with embedded cover images to {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
