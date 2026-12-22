#!/usr/bin/env python3
"""JavDB 首种桌面浏览器：启动后自动采集并显示公开可访问的列表信息。"""
import io
import queue
import threading
import time
import webbrowser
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
        ttk.Label(self.root, text="采集目标：今日首种、昨日首种  |  自动翻页、自动去重  |  双击项目打开详情页",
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
        try:
            for page in range(1, 101):
                if self.stop_event.is_set():
                    break
                url = START_URL if page == 1 else next_page_url(START_URL, page)
                response = session.get(url, timeout=TIMEOUT)
                response.raise_for_status()
                batch = parse_listing(response.text, url)
                fresh = []
                for item in batch:
                    if item["url"] not in seen:
                        seen.add(item["url"])
                        fresh.append(item)
                if not fresh and page > 1:
                    break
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
        cover_label = ttk.Label(card, text="暂无封面", width=15, anchor="center")
        cover_label.pack(side="left", padx=(0, 12))
        if item.get("cover_data"):
            try:
                im = Image.open(io.BytesIO(item["cover_data"]))
                im.thumbnail((105, 130))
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
        ttk.Button(info, text="打开详情页", command=lambda u=item["url"]: webbrowser.open(u)).pack(anchor="e", pady=(5, 0))
        for widget in (card, cover_label, info):
            widget.bind("<Double-Button-1>", lambda e, u=item["url"]: webbrowser.open(u))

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
