import contextlib
import io
import itertools
import tempfile
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

import main as run
from settings import rows_from_config
from util import zepp_helper as z

a = "13800000001&test&#&pass&10000&10000"
b = "b@example.com&more&19800&19800"
disabled = "off@example.com&test&500&600"
now = datetime(2026, 12, 28, 11, tzinfo=run.BJ)


def row(i, v, status=0):
    if v == "broken":
        return {"id": i, "enabled": True}
    user, rest = v.split("&", 1)
    password, lo, hi = rest.rsplit("&", 2)
    return {
        "user": user,
        "password": password,
        "min_step": lo,
        "max_step": hi,
        "enabled": status == 0,
        "id": i,
    }


def check():
    assert run.account(row(1, a))[1] == "test&#&pass"
    assert run.account(row(1, a))[0] == "+8613800000001"
    assert run.steps(b"test", "a", 15000, 20000, now.replace(hour=22)) in range(
        15000, 20001
    )
    assert 0 < run.steps(b"test", "a", 10000, 10000, now) < 10000
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        with (
            patch(
                "requests.sessions.Session.request",
                side_effect=AssertionError("offline"),
            ) as req,
            patch.object(
                z, "login_access_token", return_value=("access", None)
            ) as login,
            patch.object(
                z,
                "grant_login_tokens",
                return_value=("login", "app-secret", "12345", None),
            ),
            patch.object(z, "get_user_device_id", return_value="test-device"),
            patch.object(z, "check_app_token", return_value=(True, None)),
            patch.object(
                z, "post_fake_brand_data", return_value=(True, "success")
            ) as send,
            contextlib.redirect_stdout(io.StringIO()) as out,
        ):
            good = [row(10, a), row(11, disabled, 1), row(12, b)]
            assert run.run(good, root, now, dry=True, gap=0) == 0
            assert not login.called and not send.called
            assert run.run(good, root, now, gap=0) == 0
            assert [x.args[0] for x in send.call_args_list] == [
                str(run.steps(run.load_master(root), user, goal, goal, now))
                for user, goal in [("+8613800000001", 10000), ("b@example.com", 19800)]
            ]
            assert login.call_count == 2
            assert run.run(good, root, now.replace(hour=22), gap=0) == 0
            assert login.call_count == 2
            assert [x.args[0] for x in send.call_args_list[-2:]] == ["10000", "19800"]
            assert len(list(root.glob("*.bin"))) == 2
            for path in root.glob("*.bin"):
                assert b"app-secret" not in path.read_bytes()
            assert (
                run.run([row(1, a.replace("pass", "newpass"))], root, now, gap=0) == 0
            )
            assert login.call_count == 3
            send.reset_mock()
            send.side_effect = [TimeoutError("secret"), (True, "success")]
            assert (
                run.run(
                    [row(1, a), row(2, "broken"), row(3, a), row(4, b)],
                    root,
                    now,
                    gap=0,
                )
                == 1
            )
            assert send.call_count == 2 and "账号 4 成功" in out.getvalue()
            assert not any(
                t in out.getvalue()
                for t in ["138000", "b@example.com", "pass", "secret"]
            )
            assert req.call_count == 0
            assert run.run([], root, now, gap=0) == 0
    print(
        "PASS: independent ranges, disabled, preview, cache isolation, password changes, errors, duplicates, privacy, no network"
    )


def verify_profiles():
    weekdays = weekends = 0
    for n in (0, 5):
        day = now + run.timedelta(days=n)
        profiles = []
        for user in ("alpha", "beta", "gamma"):
            key = b"fixed-offline-test"
            values = [
                run.steps(
                    key, user, 18000, 25000, day.replace(hour=t // 60, minute=t % 60)
                )
                for t in range(1440)
            ]
            assert all(a <= b for a, b in itertools.pairwise(values))
            assert 18000 <= values[1320] <= 25000 and values[1320] == values[-1]
            assert values[:360] == [0] * 360
            hours = values[::60]
            inc = [b - a for a, b in itertools.pairwise(hours)]
            assert inc[13] < inc[12] and inc[13] < inc[14]
            if day.weekday() < 5:
                assert inc[8] > max(inc[10], inc[11]) and inc[18] > inc[15]
                weekdays += 1
            else:
                assert inc[8] < inc[10] and inc[8] < inc[15]
                weekends += 1
            assert hours[15] == run.steps(key, user, 18000, 25000, day.replace(hour=15))
            before = run.digest(key, "target:" + user + ":" + day.date().isoformat())
            assert values[-1] == 18000 + int.from_bytes(before[:8], "big") % 7001
            profiles.append(tuple(hours))
        assert len(set(profiles)) == 3
    assert weekdays and weekends
    print(
        "PASS: 2 days x 3 accounts x 1440 minutes, weekdays/weekends, targets and monotonicity"
    )


def verify_alerts():
    import json
    import os

    rows = [dict(row(1, a), remarks="first"), dict(row(2, b), remarks="second")]
    with (
        tempfile.TemporaryDirectory() as tmp,
        patch.dict(os.environ, {"MIMOTION_NOTIFY": "1", "PUSH_PLUS_TOKEN": "fake"}),
        patch(
            "requests.sessions.Session.request", side_effect=AssertionError("offline")
        ) as http,
        patch("requests.post") as post,
        patch.object(run, "submit", return_value=True) as submit,
    ):
        root = Path(tmp)
        post.return_value.status_code = 200
        post.return_value.json.return_value = {"code": 200}

        def at(h):
            return run.run(rows, root, now.replace(hour=h), gap=0)

        with contextlib.redirect_stdout(io.StringIO()):
            assert at(8) == 0 and not post.called
            submit.side_effect = [False, True]
            assert at(9) == 1 and post.call_count == 1
            payload = post.call_args.kwargs["json"]
            assert "first" in payload["content"] and "second" not in payload["content"]
            submit.side_effect = None
            for h in (12, 14, 17, 18, 20):
                assert at(h) == 0
            assert post.call_count == 1
            assert (
                run.run(rows, root, now.replace(hour=22), dry=True, gap=0) == 0
                and post.call_count == 1
            )
            submit.side_effect = [True, False]
            assert at(22) == 1 and post.call_count == 2
            msg = post.call_args.kwargs["json"]
            assert (
                "汇总" in msg["title"]
                and "first" in msg["content"]
                and "second" in msg["content"]
            )
            assert "今日成功 7 次，失败 1 次" in msg["content"]
            assert (
                "test&#" not in msg["content"] and "b@example.com" not in msg["content"]
            )
            submit.side_effect = None
            assert at(22) == 0 and post.call_count == 2
            tomorrow = now.replace(hour=22) + run.timedelta(days=1)
            post.return_value.json.return_value = {"code": 500}
            assert run.run(rows, root, tomorrow, gap=0) == 1 and post.call_count == 3
            post.return_value.json.return_value = {"code": 200}
            assert run.run(rows, root, tomorrow, gap=0) == 0 and post.call_count == 4
            assert json.loads((root / "daily.json").read_text())["sent"]
            assert not http.called
    print(
        "PASS: daytime silence, failure alert, 22:00 digest, dedup, retry, daily reset and dry run"
    )


def verify_config():
    rows = rows_from_config(
        {
            "USER": "a@example.com#b@example.com",
            "PWD": "one#two",
            "MIN_STEP": "100",
            "MAX_STEP": "200",
        }
    )
    assert run.account(rows[-1]) == ("b@example.com", "two", 100, 200)
    rows = rows_from_config(
        {
            "accounts": [
                {"user": "a@example.com", "password": "te&#st", "enabled": False}
            ]
        }
    )
    assert rows[0]["enabled"] is False and run.account(rows[0])[1] == "te&#st"
    assert run.label_for(dict(rows[0], remarks="a@example.com"), 1) == "账号 1"
    print("PASS: JSON and upstream CONFIG, disabled row, punctuation and privacy")


if __name__ == "__main__":
    with patch.dict(
        run.os.environ,
        {"MIMOTION_NOTIFY": "0", "GITHUB_ACTIONS": "false", "AES_KEY": ""},
    ):
        check()
        verify_profiles()
        verify_alerts()
        verify_config()
