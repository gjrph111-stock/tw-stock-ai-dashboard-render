from pathlib import Path
from typing import Any

import pandas as pd

from modules.data_loader import read_csv_safe, save_csv_safe


def normalize_stock_id(value: Any) -> str:
    text = str(value or "").strip()
    if text.endswith(".0"):
        text = text[:-2]
    return text


def ensure_columns(df: pd.DataFrame, columns: list[str]) -> pd.DataFrame:
    data = df.copy() if df is not None and not df.empty else pd.DataFrame()
    for column in columns:
        if column not in data.columns:
            data[column] = ""
    return data[columns]


def upsert_csv_row(path, key_column: str, key_value: Any, payload: dict[str, Any]) -> bool:
    file_path = Path(path)
    columns = list(dict.fromkeys([key_column, *payload.keys()]))
    df = ensure_columns(read_csv_safe(file_path), columns)

    clean_key = normalize_stock_id(key_value)
    payload = {column: payload.get(column, "") for column in columns}
    payload[key_column] = clean_key

    if df.empty:
        updated = pd.DataFrame([payload], columns=columns)
    else:
        keys = df[key_column].astype(str).map(normalize_stock_id)
        matched = keys == clean_key
        if matched.any():
            updated = df.copy()
            for column, value in payload.items():
                updated.loc[matched, column] = value
        else:
            updated = pd.concat([df, pd.DataFrame([payload], columns=columns)], ignore_index=True)

    return save_csv_safe(updated, file_path)


def delete_csv_row(path, key_column: str, key_value: Any) -> bool:
    file_path = Path(path)
    df = read_csv_safe(file_path)
    if df.empty or key_column not in df.columns:
        return True

    clean_key = normalize_stock_id(key_value)
    keys = df[key_column].astype(str).map(normalize_stock_id)
    updated = df.loc[keys != clean_key].copy()
    return save_csv_safe(updated, file_path)
