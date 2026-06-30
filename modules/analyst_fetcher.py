from __future__ import annotations

import re
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import quote, unquote, urlparse
import xml.etree.ElementTree as ET

import pandas as pd

from modules.data_loader import get_data_path, read_csv_safe, save_csv_safe

try:
    import requests
except Exception:  # pragma: no cover - Streamlit page will show a friendly error.
    requests = None


DEFAULT_YOUTUBE_CHANNELS: list[dict[str, str]] = [
    {
        "analyst": "王韋閔",
        "source_name": "雷老闆 / 王韋閔",
        "source_type": "YouTube",
        "source_url": "https://www.youtube.com/@remus_boss",
        "enabled": "TRUE",
        "note": "使用者指定頻道；分析師來源，需人工確認後才寫入觀點",
    },
    {
        "analyst": "楊育華",
        "source_name": "楊育華",
        "source_type": "YouTube",
        "source_url": "https://www.youtube.com/@richrich948",
        "enabled": "TRUE",
        "note": "使用者指定頻道；分析師來源，需人工確認後才寫入觀點",
    },
    {
        "analyst": "郭哲榮",
        "source_name": "郭哲榮",
        "source_type": "YouTube",
        "source_url": "https://www.youtube.com/@s178",
        "enabled": "TRUE",
        "note": "使用者指定頻道；分析師來源，需人工確認後才寫入觀點",
    },
    {
        "analyst": "王倚隆",
        "source_name": "王倚隆 / 老王",
        "source_type": "YouTube",
        "source_url": "https://www.youtube.com/@oldwangstock",
        "enabled": "TRUE",
        "note": "使用者指定頻道；分析師來源，需人工確認後才寫入觀點",
    },
    {
        "analyst": "謝晨彥",
        "source_name": "謝晨彥",
        "source_type": "YouTube",
        "source_url": "https://www.youtube.com/@gp52000",
        "enabled": "TRUE",
        "note": "使用者指定頻道；分析師來源，需人工確認後才寫入觀點",
    },
    {
        "analyst": "蔡侑達",
        "source_name": "理財有問必達 / 蔡侑達",
        "source_type": "YouTube",
        "source_url": "https://www.youtube.com/@uda711",
        "enabled": "TRUE",
        "note": "媒體或節目來源；只列候選，不納入分析師權重",
    },
    {
        "analyst": "東森財經",
        "source_name": "東森財經",
        "source_type": "YouTube",
        "source_url": "https://www.youtube.com/@EBCmoneyshow",
        "enabled": "TRUE",
        "note": "媒體來源；只列候選，不納入分析師權重",
    },
    {
        "analyst": "下班經濟學",
        "source_name": "下班經濟學",
        "source_type": "YouTube",
        "source_url": "https://www.youtube.com/@%E4%B8%8B%E7%8F%AD%E7%B6%93%E6%BF%9F%E5%AD%B8",
        "enabled": "TRUE",
        "note": "媒體或教育來源；只列候選，不納入分析師權重",
    },
]


def normalize_youtube_url(url: str) -> str:
    text = str(url or "").strip()
    if not text:
        return ""
    if text.startswith("@"):
        text = f"https://www.youtube.com/{text}"
    if "youtube.com/" not in text and not text.startswith("http"):
        text = f"https://www.youtube.com/@{text.lstrip('@')}"
    return text


def _request_text(url: str, timeout: int = 12) -> tuple[str, str]:
    if requests is None:
        return "", "缺少 requests 套件，請先執行 pip install -r requirements.txt"
    try:
        response = requests.get(
            url,
            timeout=timeout,
            headers={
                "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
                "Accept-Language": "zh-TW,zh;q=0.9,en;q=0.8",
            },
        )
        response.raise_for_status()
        return response.text, ""
    except Exception as exc:
        return "", f"連線失敗：{exc}"


def resolve_channel_id(channel_url: str) -> tuple[str, str]:
    url = normalize_youtube_url(channel_url)
    if not url:
        return "", "沒有提供 YouTube URL"

    parsed = urlparse(url)
    path = unquote(parsed.path.strip("/"))
    channel_match = re.search(r"(?:^|/)channel/(UC[\w-]{20,})", path)
    if channel_match:
        return channel_match.group(1), ""

    html, error = _request_text(url)
    if error:
        return "", error

    patterns = [
        r'"channelId":"(UC[\w-]{20,})"',
        r'"externalId":"(UC[\w-]{20,})"',
        r'"browseId":"(UC[\w-]{20,})"',
        r'https://www\.youtube\.com/channel/(UC[\w-]{20,})',
    ]
    for pattern in patterns:
        match = re.search(pattern, html)
        if match:
            return match.group(1), ""
    return "", "無法從頻道頁解析 channel id"


def _rss_url_for_channel(channel_id: str) -> str:
    return f"https://www.youtube.com/feeds/videos.xml?channel_id={quote(channel_id)}"


def fetch_channel_videos(source: dict[str, str], limit: int = 5) -> list[dict[str, str]]:
    channel_id, error = resolve_channel_id(source.get("source_url", ""))
    fetched_at = datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")
    base = {
        "fetched_at": fetched_at,
        "analyst": source.get("analyst", ""),
        "source_name": source.get("source_name", ""),
        "source_type": source.get("source_type", "YouTube"),
        "source_url": normalize_youtube_url(source.get("source_url", "")),
        "channel_id": channel_id,
    }

    if error:
        return [{**base, "published": "", "video_title": "", "video_url": "", "fetch_status": error}]

    xml_text, rss_error = _request_text(_rss_url_for_channel(channel_id))
    if rss_error:
        return [{**base, "published": "", "video_title": "", "video_url": "", "fetch_status": rss_error}]

    try:
        root = ET.fromstring(xml_text)
        ns = {"atom": "http://www.w3.org/2005/Atom", "yt": "http://www.youtube.com/xml/schemas/2015"}
        rows: list[dict[str, str]] = []
        for entry in root.findall("atom:entry", ns)[:limit]:
            link = entry.find("atom:link", ns)
            title = entry.findtext("atom:title", default="", namespaces=ns)
            published = entry.findtext("atom:published", default="", namespaces=ns)
            video_id = entry.findtext("yt:videoId", default="", namespaces=ns)
            rows.append(
                {
                    **base,
                    "published": published,
                    "video_title": title,
                    "video_url": link.attrib.get("href", "") if link is not None else f"https://www.youtube.com/watch?v={video_id}",
                    "fetch_status": "ok",
                }
            )
        if rows:
            return rows
        return [{**base, "published": "", "video_title": "", "video_url": "", "fetch_status": "RSS 沒有公開影片"}]
    except Exception as exc:
        return [{**base, "published": "", "video_title": "", "video_url": "", "fetch_status": f"RSS 解析失敗：{exc}"}]


def fetch_latest_items_from_sources(sources: pd.DataFrame, limit_per_channel: int = 5) -> pd.DataFrame:
    columns = ["analyst", "source_name", "source_type", "source_url", "enabled", "note"]
    if sources is None or sources.empty:
        sources = pd.DataFrame(DEFAULT_YOUTUBE_CHANNELS, columns=columns)

    rows: list[dict[str, str]] = []
    for _, source in sources.fillna("").iterrows():
        source_url = normalize_youtube_url(source.get("source_url", ""))
        source_type = str(source.get("source_type", "")).lower()
        enabled = str(source.get("enabled", "TRUE")).upper() != "FALSE"
        if not enabled or "youtube" not in source_type or not source_url:
            continue
        rows.extend(fetch_channel_videos({**source.to_dict(), "source_url": source_url}, limit=limit_per_channel))

    return pd.DataFrame(rows)


def save_latest_items(df: pd.DataFrame, path: Path | None = None) -> bool:
    file_path = path or get_data_path("analyst_latest_items.csv")
    return save_csv_safe(df, file_path)


def read_latest_items(path: Path | None = None) -> pd.DataFrame:
    return read_csv_safe(path or get_data_path("analyst_latest_items.csv"))
