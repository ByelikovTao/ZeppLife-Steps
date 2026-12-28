"""Standalone adaptation of TonyJiangWJ/mimotion. See NOTICE and LICENSE."""

import argparse
import hashlib
import hmac
import json
import os
import re
import secrets
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

from Crypto.Cipher import AES
from filelock import FileLock, Timeout

import engine
from settings import ConfigError, load_config

STATE = Path(__file__).resolve().parent / ".mimotion"
BJ = timezone(timedelta(hours=8))


def account(row):
    user = row["user"].strip()
    password = row["password"]
    if re.fullmatch(r"(?:\+86)?1[0-9]{10}", user):
        user = "+86" + user[-11:]
    elif not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", user):
        raise ValueError()
    if (
        not isinstance(password, str)
        or not password.strip()
        or password == "请替换密码"
        or user.lower().endswith(".invalid")
    ):
        raise ValueError()
    limits = [str(row[k]) for k in ("min_step", "max_step")]
    if not all(re.fullmatch(r"[0-9]{1,5}", x) for x in limits):
        raise ValueError()
    lo, hi = map(int, limits)
    if not 0 < lo <= hi <= 99999:
        raise ValueError()
    return user, password, lo, hi


def save_file(path, data):
    tmp = path.with_suffix(".tmp")
    tmp.write_bytes(data)
    tmp.chmod(0o600)
    tmp.replace(path)


def load_master(folder):
    secret = os.getenv("AES_KEY")
    if secret:
        if len(secret.encode()) < 16:
            raise ConfigError("AES_KEY 至少需要 16 字节，请使用随机生成的独立密钥")
        return hashlib.sha256(secret.encode()).digest()
    if os.getenv("GITHUB_ACTIONS") == "true":
        raise ConfigError("请设置 AES_KEY，确保临时运行器在同一天使用同一目标")
    path = folder / "master.key"
    if not path.exists():
        save_file(path, secrets.token_bytes(32))
    key = path.read_bytes()
    if len(key) != 32:
        raise ValueError()
    return key


def digest(key, data):
    return hmac.digest(key, data.encode("utf-8"), hashlib.sha256)


# 每个数字是一个小时的相对活动量，从 06:00–07:00 到 21:00–22:00。
WEEKDAY = (1, 5, 17, 7, 3, 4, 6, 1, 3, 4, 5, 12, 14, 8, 7, 3)
WEEKEND = (0, 1, 2, 6, 10, 9, 6, 3, 9, 12, 11, 9, 8, 7, 5, 2)


def steps(master, user, lo, hi, now):
    identity = user + ":" + now.date().isoformat()
    seed = digest(master, "target:" + identity)
    goal = lo + int.from_bytes(seed[:8], "big") % (hi - lo + 1)
    if now.hour >= 22:
        return goal
    if now.hour < 6:
        return 0
    profile = WEEKEND if now.weekday() >= 5 else WEEKDAY
    # 每个时段独立浮动约 ±30%，同一天重跑时复用同一组权重。
    noise = digest(master, "hours:" + identity)
    weights = [base * (70 + b * 61 // 256) for base, b in zip(profile, noise)]
    i = now.hour - 6
    elapsed = sum(weights[:i]) * 60 + weights[i] * now.minute
    return goal * elapsed // (60 * sum(weights))


def submit(folder, master, user, password, count):
    runner = engine.MiMotionRunner(user, password)
    cache = folder / (digest(master, "account:" + user).hex() + ".bin")
    key = digest(master, "token:" + json.dumps([user, password]))
    engine.user_tokens.clear()
    if cache.exists():
        buf = cache.read_bytes()
        try:
            cipher = AES.new(key, AES.MODE_GCM, nonce=buf[:12])
            saved = json.loads(cipher.decrypt_and_verify(buf[28:], buf[12:28]))
            if isinstance(saved, dict):
                engine.user_tokens[user] = saved
        except (TypeError, ValueError):
            pass  # 密码已修改或缓存损坏时重新登录
    try:
        _, ok = runner.login_and_post_step(count, count)
        if ok and engine.user_tokens.get(user):
            cipher = AES.new(key, AES.MODE_GCM, nonce=secrets.token_bytes(12))
            ciphertext, tag = cipher.encrypt_and_digest(
                json.dumps(engine.user_tokens[user]).encode()
            )
            save_file(cache, cipher.nonce + tag + ciphertext)
        return ok
    finally:
        engine.user_tokens.clear()


def label_for(row, idx):
    fallback = f"账号 {idx}"
    text = " ".join(str(row.get("remarks") or "").split())
    password = row.get("password")
    if not text or "@" in text or "&" in text or re.search(r"\d{7}", text):
        return fallback
    if isinstance(password, str) and password and password in text:
        return fallback
    return text[:40]


def notify(title, content):
    """仅发送到已配置的 PushPlus，按接口受理结果去重。"""
    import requests

    token = os.getenv("PUSH_PLUS_TOKEN", "").strip()
    if not token:
        print("PushPlus 未配置 PUSH_PLUS_TOKEN")
        return False
    payload = {
        "token": token,
        "title": title,
        "content": content,
        "template": "txt",
        "channel": os.getenv("PUSH_PLUS_CHANNEL") or "wechat",
    }
    for key, suffix in [
        ("topic", "USER"),
        ("option", "WEBHOOK"),
        ("to", "TO"),
        ("callbackUrl", "CALLBACKURL"),
    ]:
        val = os.getenv("PUSH_PLUS_" + suffix)
        if val:
            payload[key] = val
    try:
        response = requests.post(
            "https://www.pushplus.plus/send",
            json=payload,
            timeout=(5, 12),
            allow_redirects=False,
        )
        if response.status_code == 200 and response.json().get("code") == 200:
            print("PushPlus 已受理通知")
            return True
    except (requests.RequestException, ValueError, AttributeError) as exc:
        print(f"PushPlus 通知异常（{type(exc).__name__}）")
        return False
    print("PushPlus 未确认受理，请检查令牌、网络和发送记录")
    return False


def daily_state(path, now):
    date = now.date().isoformat()
    if path.exists():
        state = json.loads(path.read_text(encoding="utf-8"))
        if state.get("date") == date:
            return state
    return {"date": date, "sent": False, "rows": {}}


def run(rows, folder, now, dry=False, gap=5):
    enabled = [r for r in rows if r["enabled"]]
    print(
        f"北京时间 {now:%Y-%m-%d %H:%M} | 启用 {len(enabled)} | 已跳过 {len(rows) - len(enabled)}"
    )
    if not enabled:
        print("未启用账号，请检查 enabled 选项。")
        return 0
    master = load_master(folder)
    state_file = folder / "daily.json"
    state = daily_state(state_file, now)
    push = not dry and os.getenv("MIMOTION_NOTIFY") == "1"
    summarize = push and now.hour == 22 and not state["sent"]
    seen = set()
    report = []
    failures = 0
    attempted = False
    notify_failed = False
    for idx, row in enumerate(enabled, 1):
        rid = str(row.get("id", idx))
        label = label_for(row, rid)
        account_key = str(row.get("user") or rid).strip().casefold()
        stats = state["rows"].setdefault(
            digest(master, "stats:" + account_key).hex(), {"ok": 0, "failed": 0}
        )
        ok = False
        try:
            user, password, lo, hi = account(row)
        except (ValueError, AttributeError, KeyError, TypeError):
            result = "配置无效，请检查账号、密码和步数范围"
        else:
            identity = user.casefold()
            if identity in seen:
                result = "重复账号，已跳过"
            else:
                seen.add(identity)
                target = steps(master, identity, lo, hi, now)
                if dry or not target:
                    print(f"账号 {rid} 预览 {target} 步，未提交")
                    continue
                if attempted:
                    time.sleep(gap)
                attempted = True
                try:
                    ok = submit(folder, master, user, password, target)
                    result = (
                        f"成功 {target} 步"
                        if ok
                        else "登录或提交失败，请检查 Zepp Life 凭据和设备绑定"
                    )
                except Exception as exc:  # noqa: BLE001 - isolate errors without logging sensitive responses
                    result = f"执行异常（{type(exc).__name__}），请检查网络和缓存"
        print(f"账号 {rid} {result}")
        if not ok:
            failures += 1
            if (
                push
                and not summarize
                and not notify(
                    "Zepp Life 同步失败", f"{now:%m-%d %H:%M}  {label}\n{result}"
                )
            ):
                notify_failed = True
        if dry:
            continue
        stats["ok" if ok else "failed"] += 1
        item = f"{label}  {result}"
        if os.getenv("GITHUB_ACTIONS") != "true":
            item += f"\n今日成功 {stats['ok']} 次，失败 {stats['failed']} 次"
        report.append(item)
    if not dry:
        save_file(state_file, json.dumps(state).encode())
    if summarize:
        title = f"Zepp Life 每日汇总 {now:%m-%d}"
        if failures:
            title += f"（本次失败 {failures} 个）"
        if notify(title, "\n\n".join(report)):
            state["sent"] = True
            save_file(state_file, json.dumps(state).encode())
        else:
            notify_failed = True
    return int(failures > 0 or notify_failed)


def main(argv=None):
    parser = argparse.ArgumentParser(description="mimotion 优化版")
    parser.add_argument("--config", help="指定 JSON 配置路径")
    parser.add_argument(
        "--check", action="store_true", help="仅预览，不登录、不提交、不推送"
    )
    args = parser.parse_args(argv)
    os.umask(0o077)
    dry = args.check or os.getenv("MIMOTION_DRY_RUN") == "1"
    try:
        rows, gap = load_config(args.config)
        dry = dry or os.getenv("MIMOTION_DRY_RUN") == "1"
        STATE.mkdir(mode=0o700, parents=True, exist_ok=True)
        with FileLock(str(STATE / "task.lock"), timeout=0):
            return run(rows, STATE, datetime.now(BJ), dry, gap)
    except Timeout:
        print("已有任务运行，本次跳过")
        return 0
    except ConfigError as error:
        print(f"配置错误：{error}")
        return 2
    except (OSError, TypeError, ValueError) as exc:
        message = f"任务异常（{type(exc).__name__}），请检查配置及缓存目录权限"
        print(message)
        if not dry and os.getenv("MIMOTION_NOTIFY") == "1":
            notify("Zepp Life 任务失败", message)
        return 1


if __name__ == "__main__":
    sys.exit(main())
