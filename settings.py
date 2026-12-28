"""Read local configuration or the original project's CONFIG secret."""

import json
import os
from pathlib import Path

from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parent


class ConfigError(ValueError):
    pass


def rows_from_config(config):
    if not isinstance(config, dict):
        raise ConfigError("配置必须是 JSON 对象")
    items = config.get("accounts")
    if items is None:
        users = config.get("USER", "")
        passwords = config.get("PWD", "")
        if (
            not isinstance(users, str)
            or not isinstance(passwords, str)
            or not users
            or not passwords
        ):
            raise ConfigError("请配置 accounts 或原版 USER 和 PWD")
        users, passwords = users.split("#"), passwords.split("#")
        if len(users) != len(passwords):
            raise ConfigError("USER 和 PWD 的账号数量不一致")
        items = [{"user": u, "password": p} for u, p in zip(users, passwords)]
    if not isinstance(items, list) or not items:
        raise ConfigError("accounts 必须是非空数组")
    rows = []
    for index, item in enumerate(items, 1):
        if not isinstance(item, dict):
            raise ConfigError(f"第 {index} 项必须是 JSON 对象")
        enabled = item.get("enabled", True)
        if not isinstance(enabled, bool):
            raise ConfigError(f"第 {index} 项 enabled 应为 true 或 false")
        rows.append(
            {
                "id": index,
                "enabled": enabled,
                "remarks": item.get("name", ""),
                "user": item.get("user"),
                "password": item.get("password"),
                "min_step": item.get("min_step", config.get("MIN_STEP", 18000)),
                "max_step": item.get("max_step", config.get("MAX_STEP", 25000)),
            }
        )
    return rows


def load_config(path=None):
    # Do not take the OS login or current directory from shell USER/PWD.
    local = dotenv_values(ROOT / ".env", interpolate=False, encoding="utf-8-sig")
    raw = os.getenv("CONFIG") or local.get("CONFIG")
    try:
        if path:
            config = json.loads(Path(path).read_text(encoding="utf-8-sig"))
        elif raw:
            config = json.loads(raw)
        elif os.getenv("GITHUB_ACTIONS") == "true":
            raise ConfigError("请先设置 Actions Secret CONFIG")
        elif (ROOT / "config.json").exists():
            config = json.loads((ROOT / "config.json").read_text(encoding="utf-8-sig"))
        elif local.get("USER") and local.get("PWD"):
            config = local
        else:
            raise ConfigError(
                "请复制 config.example.json 为 config.json，或设置 CONFIG"
            )
    except (OSError, UnicodeError, json.JSONDecodeError):
        raise ConfigError(
            "无法读取配置，请检查文件路径、UTF-8 编码和 JSON 格式"
        ) from None
    rows = rows_from_config(config)
    for name in (
        "AES_KEY",
        "PUSH_PLUS_TOKEN",
        "PUSH_PLUS_CHANNEL",
        "PUSH_PLUS_USER",
        "PUSH_PLUS_WEBHOOK",
        "PUSH_PLUS_TO",
        "PUSH_PLUS_CALLBACKURL",
        "MIMOTION_NOTIFY",
        "MIMOTION_DRY_RUN",
    ):
        value = os.getenv(name) or config.get(name, local.get(name))
        if value is not None:
            os.environ[name] = str(value)
    if os.getenv("PUSH_PLUS_TOKEN") and not os.getenv("MIMOTION_NOTIFY"):
        os.environ["MIMOTION_NOTIFY"] = "1"
    try:
        gap = int(config.get("SLEEP_GAP", 5))
        if gap < 0:
            raise ValueError
    except (ValueError, TypeError):
        raise ConfigError("SLEEP_GAP 应为非负整数") from None
    return rows, gap
