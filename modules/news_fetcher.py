from __future__ import annotations

import hashlib
import re
from datetime import datetime
from urllib.parse import urljoin, urlparse

import pandas as pd

from modules.cnyes_openapi import cnyes_openapi_status
from modules.data_loader import get_data_path, read_csv_safe, save_csv_safe

try:
    import feedparser
except Exception:  # pragma: no cover
    feedparser = None

try:
    import requests
except Exception:  # pragma: no cover
    requests = None

try:
    from bs4 import BeautifulSoup
except Exception:  # pragma: no cover
    BeautifulSoup = None


NEWS_SOURCE_COLUMNS = ["source_name", "source_type", "source_url", "enabled", "category", "note"]
NEWS_ITEM_COLUMNS = [
    "item_id",
    "fetched_at",
    "source_name",
    "source_type",
    "category",
    "published",
    "title",
    "summary",
    "url",
    "fetch_status",
]

DEFAULT_NEWS_SOURCES: list[dict[str, str]] = [
    {
        "source_name": "上海證交所 603986 公告",
        "source_type": "official_announcement",
        "source_url": "https://www.sse.com.cn/assortment/stock/list/info/company/index.shtml?COMPANY_CODE=603986",
        "enabled": "TRUE",
        "category": "官方公告",
        "note": "兆易創新官方公告頁，用於記憶體與陸股半導體重大事件漏抓回補；只讀公開 metadata。",
    },
    {
        "source_name": "證券時報 半導體快訊",
        "source_type": "html_list",
        "source_url": "https://www.stcn.com/stock/",
        "enabled": "TRUE",
        "category": "陸股半導體",
        "note": "公開新聞列表，補強 A 股半導體、記憶體與公告風險事件。",
    },
    {
        "source_name": "Yahoo 股市 RSS",
        "source_type": "html_list",
        "source_url": "https://tw.stock.yahoo.com/rss-index",
        "enabled": "TRUE",
        "category": "股市",
        "note": "公開 RSS 入口；第一版只讀公開列表 metadata，不繞過會員牆。",
    },
    {
        "source_name": "MoneyDJ 即時新聞",
        "source_type": "html_list",
        "source_url": "https://www.moneydj.com/KMDJ/News/NewsRealList.aspx?a=MB010000",
        "enabled": "TRUE",
        "category": "即時新聞",
        "note": "公開列表頁，只抓標題、連結與列表摘要。",
    },
    {
        "source_name": "鉅亨網台股新聞",
        "source_type": "html_list",
        "source_url": "https://news.cnyes.com/news/cat/tw_stock_news",
        "enabled": "TRUE",
        "category": "台股新聞",
        "note": "公開台股新聞分類頁，只抓標題、連結與列表摘要，不處理付費全文。",
    },
    {
        "source_name": "鉅亨 OpenAPI（未授權保留）",
        "source_type": "cnyes_openapi",
        "source_url": "https://openapi.api.cnyes.com/swagger-ui.html#/",
        "enabled": "FALSE",
        "category": "OpenAPI",
        "note": "預設停用；未設定授權金鑰時不呼叫 OpenAPI，只保留未來 B2B 授權 adapter。",
    },
    {
        "source_name": "經濟日報即時新聞",
        "source_type": "html_list",
        "source_url": "https://money.udn.com/rank/newest/1001",
        "enabled": "TRUE",
        "category": "即時新聞",
        "note": "公開列表頁，只抓公開 metadata。",
    },
    {
        "source_name": "經濟日報證券",
        "source_type": "html_list",
        "source_url": "https://money.udn.com/money/cate/5590",
        "enabled": "TRUE",
        "category": "證券",
        "note": "公開列表頁，只抓公開 metadata。",
    },
    {
        "source_name": "TWSE RSS",
        "source_type": "manual_pending",
        "source_url": "https://www.twse.com.tw/zh/terms/rss.html",
        "enabled": "FALSE",
        "category": "公告",
        "note": "公開 RSS 說明頁不是新聞列表，第一版先保留來源，不自動抓取。",
    },
    {
        "source_name": "自由時報 RSS",
        "source_type": "html_list",
        "source_url": "https://service.ltn.com.tw/RSS",
        "enabled": "TRUE",
        "category": "新聞",
        "note": "公開 RSS 入口；第一版只抓公開列表 metadata。",
    },
    {
        "source_name": "工商時報",
        "source_type": "manual_pending",
        "source_url": "https://www.ctee.com.tw/",
        "enabled": "FALSE",
        "category": "待確認",
        "note": "尚未確認穩定公開 RSS，先列為手動來源，不強爬。",
    },
]


def now_text() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def news_sources_path():
    return get_data_path("news_sources.csv")


def news_items_path():
    return get_data_path("news_items.csv")


def ensure_default_news_sources(include_existing: bool = True, path=None) -> pd.DataFrame:
    file_path = path or news_sources_path()
    defaults = pd.DataFrame(DEFAULT_NEWS_SOURCES, columns=NEWS_SOURCE_COLUMNS).fillna("")
    if not include_existing:
        save_csv_safe(defaults, file_path)
        return defaults

    existing = read_csv_safe(file_path)
    if existing.empty:
        save_csv_safe(defaults, file_path)
        return defaults

    for column in NEWS_SOURCE_COLUMNS:
        if column not in existing.columns:
            existing[column] = ""
    existing = existing[NEWS_SOURCE_COLUMNS].fillna("")
    existing_keys = {
        (str(row.get("source_name", "")).strip(), str(row.get("source_url", "")).strip())
        for row in existing.to_dict("records")
    }
    missing_defaults = []
    for row in defaults.to_dict("records"):
        key = (str(row.get("source_name", "")).strip(), str(row.get("source_url", "")).strip())
        if key not in existing_keys:
            missing_defaults.append(row)
    if missing_defaults:
        existing = pd.concat([existing, pd.DataFrame(missing_defaults, columns=NEWS_SOURCE_COLUMNS)], ignore_index=True)
        save_csv_safe(existing[NEWS_SOURCE_COLUMNS], file_path)
    return existing[NEWS_SOURCE_COLUMNS].fillna("")


def ensure_news_sources(path=None) -> pd.DataFrame:
    data = ensure_default_news_sources(include_existing=True, path=path)
    for column in NEWS_SOURCE_COLUMNS:
        if column not in data.columns:
            data[column] = ""
    return data[NEWS_SOURCE_COLUMNS].fillna("")


def read_news_sources(path=None) -> pd.DataFrame:
    return ensure_news_sources(path)


def save_news_sources(df: pd.DataFrame, path=None) -> bool:
    data = df.copy() if df is not None else pd.DataFrame()
    for column in NEWS_SOURCE_COLUMNS:
        if column not in data.columns:
            data[column] = ""
    return save_csv_safe(data[NEWS_SOURCE_COLUMNS], path or news_sources_path())


def read_news_items(path=None) -> pd.DataFrame:
    data = read_csv_safe(path or news_items_path())
    for column in NEWS_ITEM_COLUMNS:
        if column not in data.columns:
            data[column] = ""
    return data[NEWS_ITEM_COLUMNS].fillna("")


def save_news_items(df: pd.DataFrame, path=None) -> bool:
    data = df.copy() if df is not None else pd.DataFrame(columns=NEWS_ITEM_COLUMNS)
    for column in NEWS_ITEM_COLUMNS:
        if column not in data.columns:
            data[column] = ""
    data = dedupe_news_items(data[NEWS_ITEM_COLUMNS])
    return save_csv_safe(data, path or news_items_path())


def fetch_news_from_sources(sources: pd.DataFrame | None = None, limit_per_source: int = 8) -> pd.DataFrame:
    sources = ensure_news_sources() if sources is None or sources.empty else sources.copy()
    rows: list[dict[str, str]] = []
    for _, source in sources.fillna("").iterrows():
        enabled = str(source.get("enabled", "")).strip().upper()
        if enabled not in {"TRUE", "1", "YES", "Y"}:
            rows.append(status_row(source, "來源未啟用"))
            continue
        source_type = str(source.get("source_type", "")).strip().lower()
        if source_type == "rss":
            rows.extend(fetch_rss_source(source, limit_per_source))
        elif source_type in {"html_list", "official_announcement"}:
            rows.extend(fetch_html_list_source(source, limit_per_source))
        elif source_type == "cnyes_openapi":
            rows.extend(fetch_cnyes_openapi_source(source, limit_per_source))
        else:
            rows.append(status_row(source, "手動來源或待確認 RSS，不自動抓取"))
    data = pd.DataFrame(rows, columns=NEWS_ITEM_COLUMNS)
    if data.empty:
        data = pd.DataFrame(columns=NEWS_ITEM_COLUMNS)
    return dedupe_news_items(data)


def status_row(source: pd.Series | dict, status: str) -> dict[str, str]:
    fetched_at = now_text()
    title = f"{source.get('source_name', '來源')}：{status}"
    url = str(source.get("source_url", "") or "")
    return {
        "item_id": make_item_id(url, title),
        "fetched_at": fetched_at,
        "source_name": str(source.get("source_name", "") or ""),
        "source_type": str(source.get("source_type", "") or ""),
        "category": str(source.get("category", "") or ""),
        "published": "",
        "title": title,
        "summary": str(source.get("note", "") or ""),
        "url": url,
        "fetch_status": status,
    }


def fetch_rss_source(source: pd.Series, limit: int) -> list[dict[str, str]]:
    if feedparser is None:
        return [status_row(source, "缺少 feedparser 套件")]
    url = str(source.get("source_url", "") or "").strip()
    if not url:
        return [status_row(source, "來源網址空白")]
    try:
        parsed = feedparser.parse(url)
        if getattr(parsed, "bozo", False) and not parsed.entries:
            return [status_row(source, "RSS 解析失敗")]
        entries = parsed.entries[:limit]
    except Exception as exc:
        return [status_row(source, f"RSS 抓取失敗：{exc}")]

    rows = [rss_entry_to_row(source, entry) for entry in entries]
    return rows or [status_row(source, "RSS 沒有公開項目")]


def rss_entry_to_row(source: pd.Series, entry) -> dict[str, str]:
    title = clean_text(getattr(entry, "title", ""))
    summary = clean_text(getattr(entry, "summary", "") or getattr(entry, "description", ""))
    url = str(getattr(entry, "link", "") or source.get("source_url", ""))
    published = str(getattr(entry, "published", "") or getattr(entry, "updated", ""))
    return {
        "item_id": make_item_id(url, title),
        "fetched_at": now_text(),
        "source_name": str(source.get("source_name", "") or ""),
        "source_type": str(source.get("source_type", "") or ""),
        "category": str(source.get("category", "") or ""),
        "published": published,
        "title": title or "未命名 RSS 項目",
        "summary": summary,
        "url": url,
        "fetch_status": "ok",
    }


def fetch_html_list_source(source: pd.Series, limit: int) -> list[dict[str, str]]:
    if requests is None or BeautifulSoup is None:
        return [status_row(source, "缺少 requests 或 beautifulsoup4 套件")]
    url = str(source.get("source_url", "") or "").strip()
    if not url:
        return [status_row(source, "來源網址空白")]
    try:
        response = requests.get(
            url,
            timeout=14,
            headers={
                "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
                "Accept-Language": "zh-TW,zh;q=0.9,en;q=0.8",
            },
        )
        response.raise_for_status()
    except Exception as exc:
        return [status_row(source, f"公開列表抓取失敗：{exc}")]

    soup = BeautifulSoup(decode_response_text(response), "html.parser")
    if "cnyes.com" in urlparse(url).netloc:
        rows = extract_cnyes_news_rows(source, soup, url, limit)
    else:
        rows = extract_html_news_rows(source, soup, url, limit)
    return rows or [status_row(source, "公開列表沒有可辨識新聞標題")]


def fetch_cnyes_openapi_source(source: pd.Series, limit: int) -> list[dict[str, str]]:
    status = cnyes_openapi_status()
    if not status.get("enabled"):
        return [status_row(source, status.get("message", "OpenAPI 未授權，使用公開新聞頁與本機資料"))]
    return [status_row(source, "OpenAPI adapter 已啟用，但第一版不自動取代公開新聞頁；請先逐端點驗證欄位。")]


def extract_cnyes_news_rows(source: pd.Series, soup, base_url: str, limit: int) -> list[dict[str, str]]:
    rows: list[dict[str, str]] = []
    seen: set[str] = set()
    for anchor in soup.find_all("a", href=True):
        if len(rows) >= limit:
            break
        href = str(anchor.get("href", "") or "").strip()
        if "/news/id/" not in href:
            continue
        title = clean_text(str(anchor.get("title", "") or anchor.get_text(" ", strip=True)))
        title = re.sub(r"^\d+\.\s*", "", title).strip()
        full_url = urljoin(base_url, href)
        if not is_candidate_link(full_url, title, urlparse(base_url).netloc):
            continue
        key = make_item_id(full_url, title)
        if key in seen:
            continue
        seen.add(key)
        rows.append(
            {
                "item_id": key,
                "fetched_at": now_text(),
                "source_name": str(source.get("source_name", "") or ""),
                "source_type": str(source.get("source_type", "") or ""),
                "category": str(source.get("category", "") or ""),
                "published": infer_time_text(anchor),
                "title": title,
                "summary": nearby_text(anchor),
                "url": full_url,
                "fetch_status": "ok",
            }
        )
    return rows


def extract_html_news_rows(source: pd.Series, soup, base_url: str, limit: int) -> list[dict[str, str]]:
    rows: list[dict[str, str]] = []
    seen: set[str] = set()
    domain = urlparse(base_url).netloc

    for anchor in soup.find_all("a", href=True):
        if len(rows) >= limit:
            break
        title = clean_text(anchor.get_text(" ", strip=True))
        href = str(anchor.get("href", "") or "").strip()
        full_url = urljoin(base_url, href)
        if not is_candidate_link(full_url, title, domain):
            continue
        key = make_item_id(full_url, title)
        if key in seen:
            continue
        seen.add(key)
        summary = nearby_text(anchor)
        published = infer_time_text(anchor)
        rows.append(
            {
                "item_id": key,
                "fetched_at": now_text(),
                "source_name": str(source.get("source_name", "") or ""),
                "source_type": str(source.get("source_type", "") or ""),
                "category": str(source.get("category", "") or ""),
                "published": published,
                "title": title,
                "summary": summary,
                "url": full_url,
                "fetch_status": "ok",
            }
        )
    return rows


def is_candidate_link(url: str, title: str, source_domain: str) -> bool:
    if not url.startswith("http"):
        return False
    parsed = urlparse(url)
    if source_domain and parsed.netloc and source_domain.split(":")[0] not in parsed.netloc:
        return False
    if len(title) < 8 or len(title) > 120:
        return False
    blocked = [
        "登入",
        "會員",
        "訂閱",
        "廣告",
        "App",
        "RSS",
        "Facebook",
        "Instagram",
        "YouTube",
        "首頁",
        "更多",
        "English Home",
        "日本語",
        "報表索引",
        "臺灣證券交易所",
        "台灣證券交易所",
        "創新板",
        "專區",
    ]
    if any(word.lower() in title.lower() for word in blocked):
        return False
    if title.count("�") >= 1 or sum(1 for char in title if char in "èçãåæ") >= 4:
        return False
    return True


def nearby_text(anchor) -> str:
    parent = anchor.find_parent(["li", "article", "div", "tr"])
    if not parent:
        return ""
    text = clean_text(parent.get_text(" ", strip=True))
    title = clean_text(anchor.get_text(" ", strip=True))
    if title and text.startswith(title):
        text = text[len(title) :].strip()
    return text[:260]


def infer_time_text(anchor) -> str:
    parent = anchor.find_parent(["li", "article", "div", "tr"])
    if not parent:
        return ""
    time_node = parent.find("time")
    if time_node:
        return str(time_node.get("datetime") or time_node.get_text(" ", strip=True) or "")
    text = parent.get_text(" ", strip=True)
    match = re.search(r"20\d{2}[-/]\d{1,2}[-/]\d{1,2}(?:\s+\d{1,2}:\d{2})?", text)
    return match.group(0) if match else ""


def clean_text(value: str) -> str:
    text = re.sub(r"\s+", " ", str(value or "")).strip()
    return text.replace("\u3000", " ")


def decode_response_text(response) -> str:
    raw = response.content
    candidates = []
    for encoding in [response.encoding, "utf-8", "big5", "cp950", response.apparent_encoding]:
        if encoding and encoding not in candidates:
            candidates.append(encoding)

    best_text = response.text
    best_score = mojibake_score(best_text)
    for encoding in candidates:
        try:
            text = raw.decode(encoding, errors="replace")
        except Exception:
            continue
        score = mojibake_score(text)
        if score < best_score:
            best_text = text
            best_score = score
    return best_text


def mojibake_score(text: str) -> int:
    if not text:
        return 10_000
    suspicious = "�з”ўжҘӯиіҮеәҪеҝғиЁӮй–ұçãåæè"
    return sum(text.count(char) for char in suspicious)


def make_item_id(url: str, title: str) -> str:
    key = f"{str(url or '').strip()}|{str(title or '').strip()}"
    return hashlib.sha1(key.encode("utf-8", errors="ignore")).hexdigest()[:16]


def dedupe_news_items(df: pd.DataFrame) -> pd.DataFrame:
    if df is None or df.empty:
        return pd.DataFrame(columns=NEWS_ITEM_COLUMNS)
    data = df.copy()
    for column in NEWS_ITEM_COLUMNS:
        if column not in data.columns:
            data[column] = ""
    data["item_id"] = data.apply(lambda row: row.get("item_id") or make_item_id(row.get("url", ""), row.get("title", "")), axis=1)
    data = data.drop_duplicates(subset=["item_id"], keep="last")
    data = data.sort_values(["fetched_at", "published"], ascending=False, na_position="last").reset_index(drop=True)
    return data[NEWS_ITEM_COLUMNS]
