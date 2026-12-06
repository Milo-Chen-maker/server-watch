# 用卡管理与邮箱工具

新增于 `codex/gpu-management-mail`，基于 Pi 集成分支 `be03a2b`。产品界面继续使用 Vue 3 / Element Plus；真实执行仅位于独立 Fastify 服务，Sites 和 mock 模式不执行 GPU 或 SMTP 操作。

## 用卡管理

- 按 GPU 查看真实计算进程，支持用户 / PID / 命令搜索、GPU 行筛选。
- 正常终止使用 SIGTERM；强制终止使用 SIGKILL，并再次确认。确认会列出当前 PID 的全部关联 GPU，不代表终止整个多进程训练作业。
- 每次终止先获取 60 秒的一次性确认，记录 boot ID、PID、启动 ticks、UID。通过 pidfd 固定目标并再次检查身份，避免 PID 复用。同 UID 默认直接发送信号；跨 UID 或实际权限不足时，在 Element Plus 确认弹窗输入服务账号的 sudo 密码后重试。提权程序再次通过 pidfd 检查身份，仅允许 TERM/KILL，不接受任意命令。
- 占卡为指定 GPU UUID 分配并初始化 CUDA 显存，随后睡眠持有；不执行持续计算压力测试，不提供整卡独占保证。
- 输入容量 0.0625–1024 GiB，时长 10–86400 秒；以硬件当前余量为准，至少保留 512 MiB。启动前与实际分配前分别核验余量。
- 每张卡最多一个活动占卡任务，requestId 提供幂等性。只有 CUDA 分配完成才标记运行中。手动释放、自动到期、意外退出分别记录。
- 每个占卡进程运行在独立的 `server-watch-hold-<uuid>.service` 用户服务中，有自身 monotonic 截止时间及 systemd RuntimeMaxSec 兜底。面板服务重启不会延长或结束正常占卡任务。机器重启后不会重建占卡，后台核对并更新退出状态。

## 邮箱工具

- SMTP TLS / STARTTLS 配置、指定收件人的测试发送、通知规则、最近 500 条发送记录及明确失败后的手动重试。
- SMTP 密码通过 Node AES-256-GCM 加密后写入 SQLite；GET/state 不返回明文或密文。留空保留，勾选清除删除。
- 后台每 15 秒根据真实采样和服务端阈值处理告警，支持持续时间、冷却、恢复、采集离线和占卡结束/失败通知。采集离线不会把已有 GPU 告警误判为恢复。暂停阈值告警会清除阈值告警计时，不发送假恢复。
- SQLite outbox 保留 queued / sending / accepted / partial / failed / unknown。accepted 只表示 SMTP 服务器接受。发送中断超过 120 秒会标记 unknown，不自动重发；需要人工核对收件结果。明确失败支持手动重试。
- 自动通知开关不取消已排队邮件；测试邮件也不受自动通知开关影响。首次启用占卡通知时，持久记录中尚未通知的已结束任务也会进入通知队列。
- 单机、单 Fastify 实例共享此数据目录；尚不支持多个副本共同消费邮件队列。

## 配置

现有真实采集环境变量继续生效。新增：

```text
SERVER_WATCH_ADMIN_TOKEN=<至少 32 字符的随机访问令牌>
AI_CONFIG_ENCRYPTION_KEY=<32 随机字节的 base64，复用既有持久主密钥>
SERVER_WATCH_MONITOR_MODE=script
SERVER_WATCH_DATA_DIR=<受限数据目录>
SERVER_WATCH_PYTHON=/usr/bin/python3
```

需要 Linux、NVIDIA 驱动/libcuda、Python 3.10+ 的 pidfd API、可用的 systemd 用户服务。占卡不需要安装 PyTorch 或 CUDA Toolkit。使用用户服务时应按既有部署配置保持用户会话/Linger。

访问令牌通过 Authorization 请求头提交，只保留在当前页面内存；所有管理接口都验证令牌。使用 SSH 隧道或 HTTPS。该令牌代表单个面板管理员，不是多用户登录系统；审计 actor 为 admin，跨用户终止还需服务账号具有 sudo 权限及有效的 sudo 密码；管理员访问令牌不能代替 sudo 密码。

数据新增 `SERVER_WATCH_DATA_DIR/operations.sqlite`，权限 0600，存储占卡、一次性确认、审计、加密 SMTP 配置、告警计时与邮件队列。备份时需保留原加密主密钥。

API：

- `GET /api/operations/capabilities`：部署是否支持管理功能。
- `POST /api/operations`：state、prepare、terminate、hold、release、mailConfig、mailTest、mailRetry；请求结构见 `contracts/operations.ts`。

## 26-server 测试实例

- 目录：`/data/czy/server-watch-gpu-mail-test/app`，数据：`/data/czy/server-watch-gpu-mail-test/data`。
- 服务：`server-watch-gpu-mail-preview.service`，仅监听 `127.0.0.1:3031`。
- 配置：`/data/czy/server-watch-gpu-mail-test/preview.env`，0600。管理员令牌在此文件中，未写入源码。
- 测试实例复用现有部署的 node_modules，只用于本轮验证，不替换 `/data/czy/server-watch/app` 或现有生产服务。
- 本机隧道：`ssh -N -L 127.0.0.1:3031:127.0.0.1:3031 26-server`；访问 `http://127.0.0.1:3031`。
- 停止测试面板：`systemctl --user stop server-watch-gpu-mail-preview`。已有占卡仍按各自时限释放，也可先在页面手动释放。

## 验证

在隔离目录下执行，不能指向生产数据目录：

```sh
SERVER_WATCH_TEST_ROOT=/data/czy/server-watch-gpu-mail-test python3 server/check_operations.py
SERVER_WATCH_TEST_ROOT=/data/czy/server-watch-gpu-mail-test node --import tsx server/check-operations.ts
```

Python 测试仅创建/终止自身 64 MiB 占卡任务：真实分配与释放、请求幂等与重复占卡拒绝、PID 启动标识不匹配拒绝、到期释放、正常终止、强制终止、跨 UID 拒绝、本机 TLS SMTP 端到端提交、告警冷却去重/恢复、离线不误恢复和发送中断未知状态。

Node 测试验证接口鉴权、非法输入拒绝、SMTP 密码落盘加密及 API 遮蔽。另验证实际 systemd 面板重启期间占卡继续运行并按原时限释放。

已运行 Vue/Node 类型检查、前端构建、check:core、check-assistant；已在浏览器检查真实 GPU 列表、管理解锁、占卡表单、SMTP 配置/测试/记录页面。真实外部邮箱供应商尚未配置，未声称完成外部邮箱投递验证。


### 追加真实 HTTP 测试（2026-12-06）

`python3 server/check_live_operations.py` 仅面向 `/data/czy/server-watch-gpu-mail-test` 的 3031 测试实例，拒绝在自动外部通知开启时运行。结果见 [测试报告](live-test-report-20261206.json)。

六组测试全部通过：未认证/显存不足/不存在设备拒绝；4 个并发重复请求幂等以及 4 个竞争请求仅放行一个；同一真实 PID 在 GPU 3、4 各分配 64 MiB 后终止并释放全部显存；忽略 SIGTERM 的测试进程正确显示信号已发出，重新确认后 SIGKILL 生效；旧确认不会影响后续创建的进程；实际重启面板服务后 PID/到期时间不变并到期释放。无遗留活动测试占卡。

另外通过浏览器在 GPU 4 创建 0.0625 GiB / 60 秒占卡任务，确认运行中和倒计时显示，点击释放后状态变为已释放。


### Ethereal 临时 SMTP（2026-12-06）

测试实例已配置 `smtp.ethereal.email:587` / STARTTLS。账号由 Nodemailer 自动生成，不使用个人邮箱。测试收件人填写 `alerts@server-watch.test`；Ethereal 会将邮件捕获到同一测试账号的收件箱，不投递给真实收件人。无需在产品中启用收件功能。

验证结果见 [Ethereal 测试报告](ethereal-test-report-20261206.json)：

- 26-server 的 STARTTLS 与 SMTP 认证通过。
- 通过应用后台队列发送测试邮件，并使用测试程序通过 IMAP 只读核对 Ethereal 收件箱中的 Message-ID、主题与正文。
- 基于真实磁盘采样、临时测试阈值触发 `/data` 告警；连续观察 32 秒时仅生成一次该告警，处于配置的 1800 秒冷却期内。
- 将测试磁盘阈值提高到 100% 后生成恢复通知，且收件箱验证通过；这次恢复表示指标低于测试阈值，并未清理或改变磁盘数据。
- 测试结束还原原有阈值，保留 SMTP 配置，自动通知关闭。可以在面板「邮箱工具 → 测试发送」继续手动测试。

`server/check_ethereal.py` 是本次端到端测试脚本，仅操作固定的隔离实例。其 IMAP 使用只用于核对测试结果，不属于产品收件能力。

#### 查看临时收件箱

访问 <https://ethereal.email/login>。临时账号凭据加密保存在 `/data/czy/server-watch-gpu-mail-test/ethereal-account.enc`，使用测试实例原有主密钥解密；SMTP 密码在应用数据库中也加密存储。需要查看网页登录账号密码时，在自己的终端运行：

```powershell
ssh 26-server "/data/czy/server-watch/runtime/node/bin/node /data/czy/server-watch-gpu-mail-test/tools/show-ethereal-account.cjs"
```

该命令仅在终端显示临时账号，不修改配置。不要将输出提交到仓库。Ethereal 中的邮件是临时测试内容，会在数小时后过期；本地测试报告保留验证结果，详见 <https://ethereal.email/faq>。

### sudo 终止确认（2026-12-06）

- 跨用户任务预先显示密码输入；直接终止遇到 PermissionError 时保留确认并显示密码输入。
- 输入的是运行服务的 Linux 账号密码，26-server 测试实例为 `wangbin`，不是目标任务所有者密码，也不是管理员访问令牌。
- 密码仅经请求体和子进程 stdin 使用，不进入命令行、环境变量、数据库或审计记录；成功、失败、取消或离开页面均清空输入。sudo 输出不直接返回前端。
- 使用 `sudo -k -S` 和系统 Python 的 isolated 模式，不修改 sudoers，不依赖缓存的 sudo 凭据。账号没有 sudo 权限时，输入密码仍会失败。
- 每个确认 60 秒有效，密码失败最多重试两次，之后需重新核对。默认 SIGTERM，SIGKILL 额外确认。
- 前端只在安全上下文提交密码；后端仅接受 HTTPS 或本机连接。反向代理部署应强制外部 HTTPS；测试实例使用本机 SSH 隧道。
- 专项测试：`python3 server/check_sudo.py`，使用自建 sleep 进程及模拟 sudo 认证。验证密码传输方式、不落盘、错误重试、权限失败切换和真实 pidfd 信号发送。未使用真实密码执行跨用户 sudo 终止。

## 统一界面（2026-12-06）

主导航收敛为总览、GPU 管理、存储空间、告警与通知、AI 助手；模型配置位于侧栏底部的系统设置。总览突出达到阈值的 GPU，并提供全量 GPU 与存储目录入口。空状态工具栏不再占位，正常页面顶部间距由 58px 缩为 12px。

GPU 管理提供任务进程、用户占用、占卡任务、操作记录。任务按 PID 合并，显示全部关联 GPU 的合计显存，展开可看各卡分配；筛选某张 GPU 不会隐去同一进程的其他 GPU 分配。GPU/进程详情统一使用抽屉，支持脱敏命令复制、用途分析、终止与创建占卡。

告警与通知提供当前告警、告警规则、邮件配置、发送记录。阈值与通知持续时间/冷却处于同一标签页，但分别保存；保存 SMTP 或通知规则只更新对应字段，避免带入另一标签页尚未保存的修改。邮件配置包含测试发送，发送记录可查看正文。瞬时超阈值与实际邮件发送结果分别展示。

监控与用户占用可以直接浏览。操作及私有记录共用管理员解锁弹窗，当前页面跨模块复用令牌；刷新或主动锁定后需重新解锁。锁定清除密码输入并关闭私有详情。sudo 密码仍仅用于单次终止。

本轮验证：

- Vue/Node 类型检查、前端生产构建、check:core 通过。
- 26-server 测试面板实测 5 个主导航、12px 顶部间距、GPU 筛选、用户汇总跳转、操作前解锁/取消、跨模块复用权限及主动锁定。
- 1440px 桌面、390px 窄屏检查通过，页面无横向溢出；窄屏导航收起，宽表在自身区域滚动。
- 实际读取已有 Ethereal 配置与发送记录，邮件详情正文正常；系统设置可打开模型与 API 配置。浏览器未记录 JavaScript 错误。
- 在 GPU 4 通过新界面创建 0.0625 GiB / 60 秒任务，观察到运行中及倒计时，手动释放后状态为已释放。
- 本轮没有终止其他用户任务，没有改动 SMTP 配置或开启自动通知；此前 sudo 专项与 GPU/邮件回归结果仍见上文。
