#!/usr/bin/env python3
"""JavDB 首种桌面浏览器：启动后自动采集并显示公开可访问的列表信息。"""
import io
import queue
import threading
import time
import webbrowser
import re
from pathlib import Path
from urllib.parse import urljoin, urlparse, parse_qsl, urlencode, urlunparse

import requests
from bs4 import BeautifulSoup
from PIL import Image, ImageTk
import tkinter as tk
from tkinter import ttk, messagebox

START_URL = "https://javdb.com/"
TARGET_TAGS = ("今日首种", "昨日首种")
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/125.0 Safari/537.36"
}
TIMEOUT = 25


def next_page_url(url, page):
    p = urlparse(url)
    q = dict(parse_qsl(p.query, keep_blank_values=True))
    q["page"] = str(page)
    return urlunparse(p._replace(query=urlencode(q)))


def parse_listing(html, base_url):
    """Parse movie cards, keeping the full card (including badges) when a link is found."""
    soup = BeautifulSoup(html, "html.parser")
    cards = soup.select(
        ".movie-list > .item, .movie-list .item, .movie-list .movie, "
        ".grid .item, .movie-list .item a"
    )
    if not cards:
        # Fallback links must be promoted to their containing movie card;
        # reading the anchor alone often misses the badge text beside it.
        cards = []
        for link in soup.select("a[href*='/v/']"):
            card = link.find_parent(class_="item") or link.parent
            if card and card not in cards:
                cards.append(card)

    found = []
    seen = set()
    for card in cards:
        if card.name == "a" and "/v/" in (card.get("href") or ""):
            link = card
            full_card = card.find_parent(class_="item") or card.parent
        else:
            full_card = card
            link = card.select_one("a[href*='/v/']")
        if not link:
            continue

        href = urljoin(base_url, link.get("href", ""))
        if "/v/" not in href or href in seen:
            continue
        seen.add(href)

        # Search both rendered text and markup attributes (some badge labels
        # are exposed through title/aria-label rather than visible text).
        card_text = full_card.get_text(" ", strip=True) if full_card else ""
        markup_text = str(full_card) if full_card else ""
        searchable = card_text + " " + markup_text
        tags = []
        for tag in TARGET_TAGS:
            traditional = tag.replace("种", "種")
            if tag in searchable or traditional in searchable:
                tags.append(tag)
        if not tags:
            continue

        title_node = (full_card.select_one(".video-title, .title, strong")
                      if full_card else None) or link
        title = (title_node.get_text(" ", strip=True)
                 or link.get("title", "").strip() or "（标题暂缺）")
        code_node = (full_card.select_one(".uid, .video-code, .video-title, .title")
                     if full_card else None)
        code = code_node.get_text(" ", strip=True) if code_node else ""
        img = full_card.select_one("img") if full_card else None
        cover = ""
        if img:
            cover = (img.get("data-src") or img.get("data-original")
                     or img.get("src") or "")
            if cover.startswith("data:"):
                cover = img.get("data-src") or img.get("data-original") or ""
            cover = urljoin(base_url, cover)
        found.append({
            "title": title, "code": code, "url": href, "cover": cover,
            "tag": "、".join(tags), "date": "", "actors": ""
        })
    return found


def detail_fields(session, item):
    try:
        r = session.get(item["url"], headers=HEADERS, timeout=TIMEOUT)
        r.raise_for_status()
        soup = BeautifulSoup(r.text, "html.parser")
        for row in soup.select(".panel-block, .movie-panel-info .panel-block, .video-detail .field"):
            label = row.select_one(".panel-heading, .item, strong, .field-label")
            value = row.select_one(".panel-block, .value, .field-value") or row
            label_text = label.get_text(" ", strip=True) if label else ""
            value_text = value.get_text(" ", strip=True)
            if any(k in label_text for k in ("发行日期", "发行日", "日期")) and not item["date"]:
                item["date"] = value_text
            if any(k in label_text for k in ("演员", "出演")) and not item["actors"]:
                item["actors"] = value_text
        if not item["date"]:
            node = soup.select_one(".movie-panel-info .panel-block strong, .video-detail .date")
            if node:
                item["date"] = node.get_text(" ", strip=True)
        if not item["actors"]:
            nodes = soup.select(".movie-panel-info .actor a, .actors a, a[href*='/actors/']")
            item["actors"] = "、".join(dict.fromkeys(n.get_text(" ", strip=True) for n in nodes if n.get_text(strip=True)))

        # Full-size stills are linked from the detail page preview gallery.
        preview_urls = []
        for tile in soup.select(".preview-images a.tile-item, .tile-images.preview-images a.tile-item"):
            candidates = [tile.get("href"), tile.get("data-src"), tile.get("data-original")]
            img = tile.select_one("img")
            if img:
                candidates.extend([img.get("data-src"), img.get("data-original"), img.get("src")])
            for candidate in candidates:
                if candidate and not candidate.startswith("data:"):
                    absolute = urljoin(item["url"], candidate)
                    if absolute not in preview_urls:
                        preview_urls.append(absolute)
                    break
        item["preview_urls"] = preview_urls
    except requests.RequestException:
        pass
    return item


class App:
    def __init__(self, root):
        self.root = root
        self.root.title("JavDB 首种采集器")
        self.root.geometry("1040x760")
        self.root.minsize(780, 560)
        self.events = queue.Queue()
        self.items = {}
        self.photos = []
        self.detail_windows = {}
        self.detail_gallery = {}
        self.detail_photo_refs = {}
        self.preview_cache = {}
        self.preview_counts = {}
        self.running = False
        self.stop_event = threading.Event()
        self._build()
        self.root.after(150, self.process_events)
        self.root.after(500, self.refresh)  # 启动后自动采集

    def _build(self):
        top = ttk.Frame(self.root, padding=(14, 12))
        top.pack(fill="x")
        ttk.Label(top, text="JavDB 首种采集器", font=("Microsoft YaHei UI", 17, "bold")).pack(side="left")
        self.refresh_btn = ttk.Button(top, text="刷新采集", command=self.refresh)
        self.refresh_btn.pack(side="right")
        self.status = tk.StringVar(value="软件已启动，准备自动采集……")
        ttk.Label(self.root, textvariable=self.status, padding=(16, 2)).pack(anchor="w")
        ttk.Label(self.root, text="采集目标：今日首种、昨日首种  |  自动翻页、自动去重  |  点击项目查看大图与预览图",
                  foreground="#555", padding=(16, 4)).pack(anchor="w")
        outer = ttk.Frame(self.root)
        outer.pack(fill="both", expand=True, padx=12, pady=10)
        self.canvas = tk.Canvas(outer, highlightthickness=0)
        scrollbar = ttk.Scrollbar(outer, orient="vertical", command=self.canvas.yview)
        self.list_frame = ttk.Frame(self.canvas)
        self.list_frame.bind("<Configure>", lambda e: self.canvas.configure(scrollregion=self.canvas.bbox("all")))
        self.canvas.create_window((0, 0), window=self.list_frame, anchor="nw")
        self.canvas.configure(yscrollcommand=scrollbar.set)
        self.canvas.pack(side="left", fill="both", expand=True)
        scrollbar.pack(side="right", fill="y")
        self.canvas.bind_all("<MouseWheel>", lambda e: self.canvas.yview_scroll(int(-1 * (e.delta / 120)), "units"))
        bottom = ttk.Frame(self.root, padding=(14, 4, 14, 10))
        bottom.pack(fill="x")
        ttk.Label(bottom, text="提示：只读取网站公开可访问内容；如遇登录、验证码或访问限制，请在浏览器中自行处理。",
                  foreground="#666", wraplength=950).pack(anchor="w")

    def refresh(self):
        if self.running:
            return
        self.running = True
        self.stop_event.clear()
        self.refresh_btn.configure(state="disabled")
        self.status.set("正在连接 JavDB，自动翻页采集中……")
        threading.Thread(target=self.worker, daemon=True).start()

    def worker(self):
        session = requests.Session()
        session.headers.update(HEADERS)
        found = []
        seen = set()
        seen_page_signatures = set()
        seen_yesterday_new = False
        marker_free_pages_after_boundary = 0
        try:
            # 今日首种/昨日首种 are collected only up to the 昨日新种 boundary.
            # Pages before the first boundary marker are always scanned, even if
            # they contain no target entries. After the marker has appeared,
            # stop only when a later page no longer contains that marker.
            max_pages = 500
            for page in range(1, max_pages + 1):
                if self.stop_event.is_set():
                    break
                url = START_URL if page == 1 else next_page_url(START_URL, page)
                response = session.get(url, timeout=TIMEOUT)
                response.raise_for_status()
                page_soup = BeautifulSoup(response.text, "html.parser")
                page_links = [
                    urljoin(url, a.get("href", ""))
                    for a in page_soup.select("a[href*='/v/']")
                    if a.get("href")
                ]
                page_links = list(dict.fromkeys(link for link in page_links if "/v/" in link))
                if not page_links:
                    self.events.put(("status", f"第 {page} 页没有项目，已到达列表末尾。"))
                    break
                signature = tuple(page_links)
                if signature in seen_page_signatures:
                    self.events.put(("status", f"第 {page} 页与之前页面重复，已确认到达列表末尾。"))
                    break
                seen_page_signatures.add(signature)
                page_text = page_soup.get_text(" ", strip=True) + " " + str(page_soup)
                has_yesterday_new = ("昨日新种" in page_text or "昨日新種" in page_text)
                batch = parse_listing(response.text, url)
                fresh = []
                for item in batch:
                    if item["url"] not in seen:
                        seen.add(item["url"])
                        fresh.append(item)
                for item in fresh:
                    detail_fields(session, item)
                    cover_data = None
                    if item["cover"]:
                        try:
                            image_response = session.get(item["cover"], timeout=18)
                            image_response.raise_for_status()
                            cover_data = image_response.content
                        except requests.RequestException:
                            pass
                    item["cover_data"] = cover_data
                    found.append(item)
                    self.events.put(("item", item.copy()))
                if has_yesterday_new:
                    seen_yesterday_new = True
                    marker_free_pages_after_boundary = 0
                elif seen_yesterday_new:
                    marker_free_pages_after_boundary += 1
                    self.events.put(("status", f"第 {page} 页已没有「昨日新种」标记，确认结束范围后停止。"))
                    break
                self.events.put(("status", f"已扫描第 {page} 页，找到 {len(found)} 个符合标签的项目……"))
                time.sleep(0.7)
            self.events.put(("done", f"采集完成，共显示 {len(found)} 个项目。"))
        except requests.RequestException as exc:
            self.events.put(("error", "网站连接失败或拒绝访问：" + str(exc)))
        except Exception as exc:
            self.events.put(("error", "采集时发生错误：" + str(exc)))
        finally:
            self.events.put(("finished", None))

    def add_item(self, item):
        if item["url"] in self.items:
            return
        self.items[item["url"]] = item
        card = ttk.Frame(self.list_frame, padding=9, relief="ridge")
        card.pack(fill="x", pady=5, padx=4)
        cover_label = ttk.Label(card, text="暂无封面", width=18, anchor="center", cursor="hand2")
        cover_label.pack(side="left", padx=(0, 14))
        if item.get("cover_data"):
            try:
                im = Image.open(io.BytesIO(item["cover_data"]))
                im.thumbnail((150, 190))
                photo = ImageTk.PhotoImage(im.copy())
                self.photos.append(photo)
                cover_label.configure(image=photo, text="")
            except Exception:
                pass
        info = ttk.Frame(card)
        info.pack(side="left", fill="both", expand=True)
        ttk.Label(info, text=item["title"], font=("Microsoft YaHei UI", 11, "bold"),
                  wraplength=760).pack(anchor="w")
        ttk.Label(info, text=f"标签：{item['tag']}    番号：{item['code'] or '暂未识别'}",
                  foreground="#24527a").pack(anchor="w", pady=(4, 1))
        ttk.Label(info, text=f"发行日期：{item['date'] or '详情页未识别'}",
                  foreground="#555").pack(anchor="w")
        ttk.Label(info, text=f"演员：{item['actors'] or '详情页未识别'}",
                  foreground="#555", wraplength=760).pack(anchor="w")
        actions = ttk.Frame(info)
        actions.pack(anchor="e", pady=(6, 0))
        ttk.Button(actions, text="查看大图与预览图",
                   command=lambda data=item: self.open_detail(data)).pack(side="left", padx=(0, 6))
        ttk.Button(actions, text="打开网页",
                   command=lambda u=item["url"]: webbrowser.open(u)).pack(side="left")
        self.bind_card_click(card, item)

    def bind_card_click(self, widget, item):
        # Bind every visible part of the card, not just its empty frame areas.
        if not isinstance(widget, (ttk.Button, tk.Button)):
            try:
                widget.configure(cursor="hand2")
                widget.bind("<Button-1>", lambda e, data=item: self.open_detail(data))
            except tk.TclError:
                pass
        for child in widget.winfo_children():
            self.bind_card_click(child, item)

    def safe_folder_name(self, item):
        raw = item.get("code") or item.get("title") or item.get("url", "movie")
        cleaned = re.sub(r'[<>:"/\\|?*]+', "_", raw).strip(" ._")
        return (cleaned or "movie")[:80]

    def open_detail(self, item):
        url = item["url"]
        existing = self.detail_windows.get(url)
        if existing and existing.winfo_exists():
            existing.lift()
            existing.focus_force()
            return
        win = tk.Toplevel(self.root)
        win.title(item.get("code") or item.get("title") or "项目详情")
        win.geometry("1080x820")
        win.minsize(760, 560)
        self.detail_windows[url] = win
        win.protocol("WM_DELETE_WINDOW", lambda u=url, w=win: self.close_detail(u, w))

        header = ttk.Frame(win, padding=12)
        header.pack(fill="x")
        ttk.Label(header, text=item.get("code") or "番号暂缺",
                  font=("Microsoft YaHei UI", 16, "bold")).pack(anchor="w")
        ttk.Label(header, text=item.get("title") or "标题暂缺",
                  font=("Microsoft YaHei UI", 11), wraplength=1000).pack(anchor="w", pady=(4, 2))
        ttk.Label(header, text=f"标签：{item.get('tag', '')}    发行日期：{item.get('date') or '暂缺'}    演员：{item.get('actors') or '暂缺'}",
                  wraplength=1000, foreground="#555").pack(anchor="w")
        ttk.Button(header, text="在浏览器中打开原网页",
                   command=lambda u=url: webbrowser.open(u)).pack(anchor="e", pady=(6, 0))

        body = ttk.Frame(win, padding=(12, 0, 12, 12))
        body.pack(fill="both", expand=True)
        cover_box = ttk.LabelFrame(body, text="封面大图", padding=8)
        cover_box.pack(fill="x", pady=(0, 10))
        cover_label = ttk.Label(cover_box, text="封面加载中……", anchor="center")
        cover_label.pack(fill="x")
        self.detail_photo_refs[url] = []
        if item.get("cover_data"):
            self.set_detail_image(cover_label, item["cover_data"], (430, 540), url)

        gallery_box = ttk.LabelFrame(body, text="预览图（从项目详情页提取）", padding=8)
        gallery_box.pack(fill="both", expand=True)
        gallery_canvas = tk.Canvas(gallery_box, highlightthickness=0)
        gallery_scroll = ttk.Scrollbar(gallery_box, orient="vertical", command=gallery_canvas.yview)
        gallery_inner = ttk.Frame(gallery_canvas)
        gallery_inner.bind("<Configure>", lambda e: gallery_canvas.configure(scrollregion=gallery_canvas.bbox("all")))
        gallery_canvas.create_window((0, 0), window=gallery_inner, anchor="nw")
        gallery_canvas.configure(yscrollcommand=gallery_scroll.set)
        gallery_canvas.pack(side="left", fill="both", expand=True)
        gallery_scroll.pack(side="right", fill="y")
        self.detail_gallery[url] = gallery_inner
        self.preview_counts[url] = 0
        ttk.Label(gallery_inner, text="正在读取并下载详情页预览图……",
                  foreground="#666").grid(row=0, column=0, sticky="w", padx=8, pady=8)
        threading.Thread(target=self.download_previews, args=(item.copy(),), daemon=True).start()

    def close_detail(self, url, win):
        self.detail_windows.pop(url, None)
        self.detail_gallery.pop(url, None)
        self.detail_photo_refs.pop(url, None)
        self.preview_counts.pop(url, None)
        win.destroy()

    def set_detail_image(self, label, data, size, key):
        try:
            im = Image.open(io.BytesIO(data)).convert("RGB")
            im.thumbnail(size)
            photo = ImageTk.PhotoImage(im.copy())
            self.detail_photo_refs.setdefault(key, []).append(photo)
            label.configure(image=photo, text="")
            label.bind("<Button-1>", lambda e, raw=data: self.show_full_image(raw))
        except Exception:
            label.configure(text="图片无法显示")

    def show_full_image(self, data):
        win = tk.Toplevel(self.root)
        win.title("图片预览")
        win.geometry("1000x800")
        holder = ttk.Label(win, text="")
        holder.pack(fill="both", expand=True, padx=10, pady=10)
        self.set_detail_image(holder, data, (940, 730), "full-" + str(id(win)))

    def download_previews(self, item):
        urls = item.get("preview_urls") or []
        movie_dir = Path.home() / "Pictures" / "JavDB-Scraper" / self.safe_folder_name(item)
        try:
            movie_dir.mkdir(parents=True, exist_ok=True)
        except OSError:
            movie_dir = Path.home() / "JavDB-Scraper" / self.safe_folder_name(item)
            movie_dir.mkdir(parents=True, exist_ok=True)
        session = requests.Session()
        session.headers.update(HEADERS)
        if item.get("cover_data"):
            try:
                ext = Path(urlparse(item.get("cover", "")).path).suffix or ".jpg"
                (movie_dir / ("cover" + ext)).write_bytes(item["cover_data"])
            except OSError:
                pass
        count = 0
        for index, image_url in enumerate(urls[:60], start=1):
            if image_url in self.preview_cache:
                data = self.preview_cache[image_url]
            else:
                try:
                    response = session.get(image_url, timeout=25)
                    response.raise_for_status()
                    data = response.content
                    if not data:
                        continue
                    self.preview_cache[image_url] = data
                except requests.RequestException:
                    continue
            try:
                ext = Path(urlparse(image_url).path).suffix.lower()
                if ext not in (".jpg", ".jpeg", ".png", ".webp", ".gif"):
                    ext = ".jpg"
                (movie_dir / f"preview_{index:02d}{ext}").write_bytes(data)
            except OSError:
                pass
            count += 1
            self.events.put(("preview_image", (item["url"], data)))
            time.sleep(0.12)
        self.events.put(("preview_done", (item["url"], count, str(movie_dir))))

    def add_preview_thumbnail(self, url, data):
        inner = self.detail_gallery.get(url)
        win = self.detail_windows.get(url)
        if inner is None or win is None or not win.winfo_exists():
            return
        index = self.preview_counts.get(url, 0) + 1
        self.preview_counts[url] = index
        if index == 1:
            for child in inner.winfo_children():
                child.destroy()
        try:
            im = Image.open(io.BytesIO(data)).convert("RGB")
            im.thumbnail((170, 130))
            photo = ImageTk.PhotoImage(im.copy())
            self.detail_photo_refs.setdefault(url, []).append(photo)
            cell = ttk.Frame(inner, padding=5, relief="ridge")
            cell.grid(row=(index - 1) // 5, column=(index - 1) % 5, padx=4, pady=4, sticky="n")
            thumb = ttk.Label(cell, image=photo, cursor="hand2")
            thumb.pack()
            thumb.bind("<Button-1>", lambda e, raw=data: self.show_full_image(raw))
            ttk.Label(cell, text=f"预览图 {index}", foreground="#555").pack()
        except Exception:
            pass

    def process_events(self):
        try:
            while True:
                kind, payload = self.events.get_nowait()
                if kind == "item":
                    self.add_item(payload)
                elif kind == "status":
                    self.status.set(payload)
                elif kind == "done":
                    self.status.set(payload)
                elif kind == "error":
                    self.status.set(payload)
                    messagebox.showwarning("采集提示", payload)
                elif kind == "preview_image":
                    movie_url, data = payload
                    self.add_preview_thumbnail(movie_url, data)
                elif kind == "preview_done":
                    movie_url, count, folder = payload
                    inner = self.detail_gallery.get(movie_url)
                    win = self.detail_windows.get(movie_url)
                    if inner is not None and win is not None and win.winfo_exists() and count == 0:
                        for child in inner.winfo_children():
                            child.destroy()
                        ttk.Label(inner, text="详情页没有找到预览图，或图片暂时无法下载。",
                                  foreground="#777").grid(row=0, column=0, sticky="w", padx=8, pady=8)
                    self.status.set(f"预览图下载完成：{count} 张；保存位置：{folder}")
                elif kind == "finished":
                    self.running = False
                    self.refresh_btn.configure(state="normal")
        except queue.Empty:
            pass
        self.root.after(150, self.process_events)


def main():
    root = tk.Tk()
    try:
        style = ttk.Style()
        if "vista" in style.theme_names():
            style.theme_use("vista")
    except Exception:
        pass
    App(root)
    root.mainloop()


if __name__ == "__main__":
    main()
