# V2.6.2 单机部署与恢复

## 先做隔离演练

在项目根目录使用 Python 3.10 以上版本，安装 httpx 和 Docker Compose v2 以上版本。以下命令默认使用 Docker，需有可运行的本地引擎及可挂载的临时目录。脚本不会挂载项目的 data 目录或读取项目 .env。

```bash
.venv/bin/python scripts/deploy_check.py
```

脚本在临时目录中构建镜像，使用独立 Compose 项目、随机回环端口与模拟账户。依次检查前端入口、账户模式、就绪状态、强制停止后的任务标记和私人备注。接着创建备份、校验、修改原库备注，恢复到新目录并重建服务。旧会话必须返回 401，重新登录应读到备份时的备注。最后移除本次演练容器和项目镜像，构建缓存可能保留。不要在启用 Python 优化模式时执行。

也可以在完整安装后端依赖、执行 `npm --prefix web run build` 后运行 `.venv/bin/python scripts/deploy_check.py --native`。它使用本机 Uvicorn，适合区分应用故障和容器环境故障。旧版表结构迁移与重复初始化由 `bash scripts/check.sh backend` 单独检查。

## 使用独立数据目录启动

先确认 Docker 引擎正在运行，且 `docker compose version` 和 `docker buildx version` 可用。以下命令适用于普通 Linux 或 macOS 用户。不要让两个实例同时使用同一数据目录。

```bash
test -f .env || cp .env.example .env
export RADAR_DATA_DIR="$PWD/data/compose"
export RADAR_PORT=18000
export RADAR_UID="$(id -u)" RADAR_GID="$(id -g)"
mkdir -p "$RADAR_DATA_DIR"
docker compose up --build -d --wait
docker compose ps
curl -fsS http://127.0.0.1:18000/api/ready
```

在浏览器打开 [本机门户](http://127.0.0.1:18000)。新目录下需重新注册。如果只做本机体验，在启动前将 .env 的 SCHEDULER_ENABLED 设为 false，检查推送与模型配置。容器读取 .env，规则目录只读。上述 export 只对当前终端生效，后续操作需保持一致。未设置变量时使用 ./data、端口 8000、UID 和 GID 10001，确保目录可写。新旧服务切换前请先备份。

- `/api/health` 检查进程是否响应。`/api/ready` 只读检查主库岗位表和账户模式下的账户、会话表。不可读时返回 503，不会创建新的空库。
- Docker 每 5 秒检查就绪状态。启动宽限期 15 秒，连续失败 3 次会标为 unhealthy。重启策略处理进程退出，单纯探针失败需查看 `docker compose logs --tail 80 recruit-radar`。
- 构建若卡在域名解析，分别检查虚拟机 DNS、引擎拉取镜像和本机 Buildx 认证请求的网络。使用代理时需让回环请求直连，避免探针误报。不要把个人代理地址提交到仓库。

## 备份、恢复与回退

先在低峰期执行备份和验证。将下方编号换成 backup 输出的 id。请将完整快照另存到受保护的介质，另行保管 .env 和规则。

```bash
docker compose exec -T recruit-radar python -m app.backups backup
snapshot=替换为备份编号
docker compose exec -T recruit-radar python -m app.backups verify "$snapshot"
docker compose exec -T recruit-radar python -m app.backups restore "$snapshot" "/app/data/restore-$snapshot"
```

恢复目标必须尚不存在。检查上面三条命令均成功后再切换。快照之后产生的记录仍留在原目录，切换前暂停业务写入并确认数据时间点。

```bash
original="$RADAR_DATA_DIR"
docker compose down
export RADAR_DATA_DIR="$original/restore-$snapshot"
docker compose up -d --wait
docker compose exec -T recruit-radar python -m app.backups check
```

重新登录并抽查私有记录。恢复副本不保留登录会话。若需回退，在同一终端执行 `docker compose down`，再执行 `export RADAR_DATA_DIR="$original"` 和 `docker compose up -d --wait`。两份目录的新增写入不会自动合并。

## 2026-12-20 本地验证

在 Apple Silicon 上使用 Colima、Docker Compose 5.8.1 和 Buildx 构建 Linux ARM64 镜像。初次启动、强制停止后重新创建容器、切换至恢复副本后三次均达到 Healthy。主库和一个账户库通过检查，旧会话失效，重新登录后私人备注与备份时一致。验证的是显式重建流程，未测宿主机断电或自动重启耗时。GitHub 托管环境仍待远程运行。

Homebrew 安装的 Compose 和 Buildx 插件可能位于 `$(brew --prefix)/lib/docker/cli-plugins`。如果 Docker CLI 找不到它们，可将该目录的绝对路径加入 Docker 客户端配置的 cliPluginsExtraDirs 数组，保留其他配置。此次使用临时 DOCKER_CONFIG 和独立 Colima 配置，没有修改日常 Docker 客户端的默认插件目录。再次演练前需启动自己的引擎，并确保它能挂载 TMPDIR。演练时仅需开放临时目录。
