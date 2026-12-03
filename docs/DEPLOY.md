# Yardkoo 0.1 生产部署手册（Ubuntu VPS + Caddy）

目标形态：单台美东 Ubuntu VPS（DigitalOcean / Vultr / Hetzner 均可，2 GB 内存足够），
systemd 跑 gunicorn（**单 worker + 4 线程**），Caddy 反向代理并自动签发 HTTPS 证书，
SQLite 与证据照片留在本机磁盘，cron 每日热备份与照片清理。

> 单 worker 是有意为之：登录限流计数在进程内缓存，多 worker 会各算各的；
> SQLite 单写者也避免写锁竞争。单门店规模下 4 线程绰绰有余。

## 0. 前置条件

- 一台 Ubuntu 24.04 LTS VPS（美东机房），能用 SSH 密钥登录 root。
- 一个域名或二级域名（下文用 `ops.example.com` 占位），可修改其 DNS A 记录。
- 本地仓库已是 `github.com/yimgao/yardkoo` 的最新 `main`。

## 1. 服务器基础加固

```sh
adduser yardkoo && usermod -aG sudo yardkoo   # 运行应用的非 root 用户
rsync --copy-keys yardkoo@<服务器IP>           # 改用密钥登录
# /etc/ssh/sshd_config: PasswordAuthentication no 后 systemctl reload ssh
apt update && apt upgrade -y
apt install -y ufw sqlite3
ufw allow OpenSSH && ufw allow 80 && ufw allow 443 && ufw enable
```

## 2. 安装应用

```sh
sudo mkdir -p /opt/yardkoo && sudo chown yardkoo: /opt/yardkoo
sudo -u yardkoo git clone https://github.com/yimgao/yardkoo.git /opt/yardkoo
cd /opt/yardkoo
curl -LsSf https://astral.sh/uv/install.sh | sh   # 或 apt 装 uv
uv sync                                            # 建 .venv（含 gunicorn）
cp deploy/env.example deploy/env
```

编辑 `deploy/env`（权限 600）：
- `DJANGO_SECRET_KEY`：`openssl rand -base64 48` 生成，只放这一处。
- `YARDKOO_ALLOWED_HOSTS=ops.example.com`（逗号分隔，可带空格）。
- `YARDKOO_SECURE_COOKIES=1` 保持开启（Caddy 提供 HTTPS）。
- `YARDKOO_WEEK_START`：周一 `0` / 周日 `6`（**上线前定死，之后再改要动数据口径**）。
- 其余按注释保持默认（预筛 `0`、照片保留 90 天、DEBUG 0、`YARDKOO_SERVE_STATIC=0`）。

```sh
set -a && . deploy/env && set +a
mkdir -p data
uv run python manage.py migrate               # 全新空库，绝不用 seed_demo
printf '%s\n' '一个足够长的Owner密码' | uv run python manage.py bootstrap_owner \
    --username morgan --first-name Morgan --last-name Chen --password-stdin
# （或交互式运行，命令会提示输入两遍密码；密码不落日志）
```

## 3. systemd + Caddy

```sh
sudo cp deploy/yardkoo.service /etc/systemd/system/
sudo systemctl daemon-reload && sudo systemctl enable --now yardkoo
curl -s http://127.0.0.1:8000/login/ -o /dev/null -w '%{http_code}\n'   # 应为 200

sudo apt install -y caddy
sudo cp deploy/Caddyfile.example /etc/caddy/Caddyfile   # 把占位域名改成真实域名
sudo systemctl reload caddy
# DNS A 记录指到服务器 IP 后，稍等片刻 https://ops.example.com 即有证书
```

Caddy 直接从 `/opt/yardkoo/static` 托管 `/static/*`（只读静态文件），
其余全部流量（含需要登录的照片接口）交给 gunicorn；
`data/` 永不出现在 Caddy 的 file_server 里。

## 4. cron：备份与照片清理

```sh
crontab -e    # 参考 deploy/cron.example
#   30 3 * * * 备份（SQLite 热备份 + media，本地滚动 14 天）
#   15 4 * * * purge_photos（按保留天数清理证据照片，参考图永不清）
```

异地副本：装 `rclone`，在 `deploy/env` 设 `YARDKOO_BACKUP_REMOTE=r2:yardkoo-backups`
（Cloudflare R2 / Backblaze B2 均可），备份脚本会自动 `rclone copy`。
**强烈建议开**：单台 VPS 挂了，这是唯一能救回照片和数据的副本。

## 5. 恢复演练（上线当天必做一次）

```sh
systemctl stop yardkoo
cp data/yardkoo.sqlite3 data/yardkoo.sqlite3.broken
cp backups/<最新快照>/yardkoo.sqlite3 data/yardkoo.sqlite3
rm -rf data/media && cp -R backups/<最新快照>/media data/media
systemctl start yardkoo
sqlite3 data/yardkoo.sqlite3 "PRAGMA integrity_check;"   # → ok
```

手册编写时已在开发库实测：热备份（`sqlite3 .backup`）+ `integrity_check` ok +
逐表行数与在用库一致 + `data/media` 完整入档。

## 6. 上线冒烟清单（每条点一遍）

1. `https://` 打开登录页，证书有效，混合内容无告警。
2. Owner 登录 → Accounts 建一个经理、两个员工（界面发首次密码）。
3. 经理登录 → 排一周班 → Review & publish。
4. 员工手机登录 → My availability 提交（页变只读）→ 经理 Availability 页 Reset 一次 → 员工再提交。
5. 经理发布班表 → 生成 checklist → 员工提交带照片任务 → 经理审核通过。
6. Owner Overview：待办、工时、活动日志（含刚才每一步的英文记录）。
7. 连错同一账号密码 10 次 → 第 11 次出现 Too many attempts（限流生效）。
8. 手动跑一次 `deploy/backup.sh`，检查 `backups/` 出现当日快照。
9. 手机 Safari 真机过一遍核心页面（登录、我的班表、checklists、Availability）。
10. 次日检查 cron 日志有备份与清理记录。

## 7. 日常运维

- 更新：`git pull && uv sync && set -a && . deploy/env && set +a && uv run python manage.py migrate && sudo systemctl restart yardkoo`
- 日志：`journalctl -u yardkoo -f`；备份日志 `/var/log/yardkoo-backup.log`。
- 登录限流为进程内缓存：保持单 worker；若未来扩到多进程，先给 `CACHES` 换共享后端。
- 已知上线边界：预筛是本地模拟（保持关闭）；照片/审计留存期政策待定（默认 90 天）。
