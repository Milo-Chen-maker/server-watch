# 内网 IP 访问与 tmux 运行

2026-12-07 按用户要求将 26-server 的独立测试实例切换为 tmux 前台进程。

- 地址：`http://172.18.132.26:3031/console/index.html`
- 监听：`0.0.0.0:3031`（IPv4）。访问者需要能连接此服务器内网地址。
- tmux 会话：`server-watch`，属于 SSH 登录账号 `wangbin`。
- 应用目录：`/data/czy/server-watch-gpu-mail-test/app`
- 原配置及数据继续使用 `preview.env` 与 `data`，没有复制或重置凭据。
- 原 `server-watch-gpu-mail-preview` transient systemd 服务已停止，避免后台重复启动。

SSH 登录 26-server 后，进入运行窗口：

```bash
tmux attach -t server-watch
```

在窗口内按 `Ctrl+C`，服务器会关闭。只退出查看、保持运行：先按 `Ctrl+B`，松开后按 `D`。

不进入窗口也可以正常停止：

```bash
tmux send-keys -t server-watch C-c
```

进程退出后该单窗口会话通常也会结束。重新启动：

```bash
tmux new-session -d -s server-watch \
  -c /data/czy/server-watch-gpu-mail-test/app \
  'bash scripts/run-preview-server.sh'
```

查看运行状态：

```bash
tmux list-sessions
curl -fsS http://127.0.0.1:3031/api/health
```

启动脚本使用 Node `--env-file` 读取现有配置，命令行不携带密钥。可用 `SERVER_WATCH_LISTEN_HOST`、`SERVER_WATCH_LISTEN_PORT`、`SERVER_WATCH_PREVIEW_ROOT`、`SERVER_WATCH_NODE_BIN` 调整启动位置与监听参数。tmux 不提供开机自启；服务器重启后需要重新执行启动命令。

当前为普通 HTTP、可信内网部署，尚未补全站登录与角色权限，不应映射到公网。远程普通 HTTP 提交 sudo 密码仍被拒绝；需要 sudo 时继续使用 SSH 隧道或另行部署 HTTPS。停止面板不会终止其他用户的 GPU 任务，既有显存预留进程仍按自己的到期时间释放。

验证：服务器监听 `0.0.0.0:3031`，tmux 内为存活的 Node 进程，原 systemd 服务为 inactive；从开发机通过服务器 IP 获取 `/api/health` 返回 `status: ok`，控制台页面返回 HTTP 200。
