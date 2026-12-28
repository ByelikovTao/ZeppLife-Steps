# mimotion 优化版

> 本项目在 **[TonyJiangWJ/mimotion](https://github.com/TonyJiangWJ/mimotion)** 的基础上修改，原作者为 [TonyJiangWJ](https://github.com/TonyJiangWJ)。感谢原作者及上游贡献者。改编所依据的[源码版本](https://github.com/TonyJiangWJ/mimotion/tree/e64b592a5ad508daf42c1804fa157dc62b19b068)和具体改动见 [NOTICE](NOTICE)。

Zepp Life（原小米运动）多账号刷步数脚本。用 Python 独立运行，或通过 GitHub Actions 定时执行。每个账号可以单独启停、设置步数范围，工作日和周末按不同节奏分配步数。

[本地部署](#本地部署) · [GitHub Actions](#github-actions) · [通知设置](#通知设置) · [常见问题](#常见问题)

## 新版改了什么

| 功能 | 实际效果 |
| --- | --- |
| 每个账号单独管理 | 各自设置步数上下限和备注。停用一个账号，不用修改其他账号的配置。 |
| 工作日和周末分开计算 | 周一至周五早晚通勤时段增长较快，午休时放缓。周末上午起步较晚，下午分配的步数更多。 |
| 同一天重复运行 | 每个账号的目标和小时权重按天确定。配置和缓存主密钥不变时，同一分钟重跑得到相同结果，晚些时候计算的累计值不会降低。 |
| 每天 8 个时间点 | 相比 08:00 到 22:00 每小时执行一次的 15 次方案，每天少运行 7 次（约 47%），仍保留早晚通勤、午休和睡前的时间点。 |
| 一个账号失败，其他账号继续 | 重复账号只处理第一条有效配置。不同账号串行执行，相隔 5 秒。任务锁防止多次启动后并行提交。 |
| 可预览、可核对 | 预览模式只计算步数，不登录、不提交、不推送。正式运行的通知优先显示备注，日志用编号区分账号。 |

## 同样的目标，两天有什么区别？

下面是用演示数据算出的两条曲线，两天的目标均为 **20,000 步**。表中是各时刻的**当天累计值**，不用把各行相加。

| 北京时间 | 周二 | 周六 |
| --- | ---: | ---: |
| 08:00 | 1,384 | 150 |
| 09:00 | 5,586 | 603 |
| 12:00 | 8,337 | 5,761 |
| 14:00 | 9,592 | 7,642 |
| 17:00 | 11,602 | 14,361 |
| 18:00 | 13,919 | 16,381 |
| 20:00 | 18,051 | 18,588 |
| 22:00 | **20,000** | **20,000** |

每天先选定一个目标，再让各小时的活动权重独立浮动约 30%，按权重占比计算累计步数。手动执行时也会计入本小时已过去的分钟。周末按星期六、星期日判断，未单独处理调休和法定节假日。脚本不读取手环或手机刚刚记录的实际步数。

## 本地部署

推荐 Python 3.11。在安装了 Git 和 Python 的终端中运行以下命令。

```bash
git clone https://github.com/ByelikovTao/mimotion-optimized.git
cd mimotion-optimized
python -m venv .venv
```

在 Linux 或 macOS 中运行 `source .venv/bin/activate`。在 Windows PowerShell 中运行 `.\.venv\Scripts\Activate.ps1`。随后安装依赖并运行离线检查。

```bash
python -m pip install -r requirements.txt
python test_offline.py
```

### 1. 配置账号

复制 [config.example.json](config.example.json) 并重命名为 `config.json`。下面的两个账号均为无效占位符，默认关闭。请将需要使用的账号改为自己的 Zepp Life 手机号或邮箱，填入密码，再把对应的 `enabled` 改为 `true`。

```json
{
  "accounts": [
    {
      "name": "账号 A",
      "user": "alice@example.invalid",
      "password": "请替换密码",
      "min_step": 18000,
      "max_step": 25000,
      "enabled": false
    },
    {
      "name": "账号 B",
      "user": "bob@example.invalid",
      "password": "请替换密码",
      "min_step": 10000,
      "max_step": 15000,
      "enabled": false
    }
  ],
  "SLEEP_GAP": 5
}
```

- `name` 是通知中的昵称。请勿填入密码、手机号或令牌。
- `min_step` 和 `max_step` 是 **22:00 的目标区间**，取值为 1 到 99999 的整数。两者相同即可固定目标。省略时默认为 18000 和 25000。
- `SLEEP_GAP` 是不同账号之间的等待秒数，默认为 5。JSON 数组中的密码可以包含 `#` 和 `&`。

### 2. 先预览，再提交

```bash
python main.py --check
```

看到「预览」和「未提交」就表示程序已经读到启用的账号。预览不会验证密码是否正确。确认目标范围后，执行 `python main.py` 进行一次实际同步。

### 3. 每天执行 8 次

本地运行一次就退出。常驻 Linux 主机可以使用 `crontab -e` 配置定时任务。下面假设系统时区是北京时间，项目目录为 `/opt/mimotion-optimized`。请按实际安装路径修改。

```cron
0 8,9,12,14,17,18,20,22 * * * cd /opt/mimotion-optimized && .venv/bin/python main.py
```

请只选择一种调度方式，避免本地任务和 GitHub Actions 同时提交同一账号。

## GitHub Actions

[内置工作流](.github/workflows/run.yml)只读取仓库内容，无需配置 GitHub PAT。**默认不执行定时同步**，手动触发默认只预览。

1. 将仓库 Fork 到自己的 GitHub 账号，按需在 **Actions** 页面启用工作流。
2. 打开自己仓库的 **Settings → Secrets and variables → Actions**，在 **Secrets** 中添加以下值。

| Secret | 必填 | 值 |
| --- | --- | --- |
| `CONFIG` | 是 | 上面完整的 JSON，含自己的账号、密码和启停设置 |
| `AES_KEY` | 是 | 独立生成并长期保留的随机密钥，至少 16 字节。可在本地运行 `python -c "import secrets; print(secrets.token_hex(32))"` 生成 |
| `PUSH_PLUS_TOKEN` | 否 | 需要通知时填写自己的 PushPlus Token |

3. 打开 **Actions → mimotion 优化版 → Run workflow**，勾选「仅预览」验证配置。确认后可取消勾选再手动执行一次。
4. 需要定时同步时，在 **Variables** 中新增仓库变量 `MIMOTION_ENABLED`，值为 `1`。将其设为 `0` 即可暂停定时运行。

工作流使用 UTC 表达式 `0 0,1,4,6,9,10,12,14 * * *`，对应上表的 8 个北京时间。实际启动可能受排队影响，脚本按执行时的北京时间计算。

| 运行方式 | 登录缓存 | 晚间汇总 |
| --- | --- | --- |
| 本地并保留 `.mimotion/` | 可跨次复用 | 包含当天成功和失败次数，已受理的汇总当天去重 |
| GitHub 托管运行器 | 每次使用新的临时环境 | 只汇总本次结果，跨次手动重跑可能重复推送 |

工作流不会把个人登录令牌、缓存或主密钥提交回仓库。固定的 `AES_KEY` 可以让不同运行器在同一天算出一致的目标和时间分配。公开仓库的 Actions 日志可能对其他人可见，日志中会显示账号序号、执行结果和步数。

## 通知设置

本地使用时，复制 [.env.example](.env.example) 为 `.env` 并设置以下两项。GitHub Actions 用户在 Secrets 中填入 `PUSH_PLUS_TOKEN` 后默认开启通知。

```dotenv
MIMOTION_NOTIFY=1
PUSH_PLUS_TOKEN=替换为自己的令牌
```

- 平时成功不推送，单个账号失败立即提醒，其他账号继续执行。
- 北京时间 22 点运行时，把启用账号的结果合并到一条汇总里。当次失败也写入汇总。
- 优先显示账号昵称。未填写或检测到疑似联系方式时使用账号编号。
- PushPlus 返回受理成功后，本地记录当天已发送。最终送达情况以 PushPlus 为准。

## 常见问题

**可以沿用原版配置吗？**

可以。在 `CONFIG` 中仍可使用 `USER`、`PWD`、`MIN_STEP`、`MAX_STEP` 和 `SLEEP_GAP`。旧格式用 `#` 分隔多账号和密码，两边数量必须一致。密码含 `#`、需要独立目标或单独停用时，请改用 `accounts` 数组。原版单账号的 `.env` 也支持 `USER` 与 `PWD`。

配置读取顺序为 `--config 路径`、`CONFIG`、项目目录中的 `config.json`、本地 `.env` 中的 `USER` 与 `PWD`。不会把操作系统的同名登录用户与工作目录当成凭据。

**怎么运行后没有提交？**

检查 `enabled`、`--check` 和 `MIMOTION_DRY_RUN`。北京时间 06:00 前或计算结果为 0 时跳过提交。22:00 后保持当天目标。接口异常时，请先检查 Zepp Life 登录状态、设备绑定和网络。

**哪些文件需要保密？**

`config.json`、`.env` 和 `.mimotion/` 都已加入 [.gitignore](.gitignore)。本地缓存按账号加密，主密钥与缓存都在本机，仍需保护文件访问权限。不要把真实凭据粘贴进示例、截图、Issue 或公开日志。更换主密钥会改变当天目标并使旧缓存失效。

仅使用本人或获授权的账号。模拟步数不代表实际运动量，请遵守所用服务的规则。第三方接口可能变化，无法保证持续可用。

## 来源与许可

原项目为 [TonyJiangWJ/mimotion](https://github.com/TonyJiangWJ/mimotion)。此仓库是独立维护的修改版，沿用 [Apache License 2.0](LICENSE)。[NOTICE](NOTICE) 列出了原始版本和文件改动。
