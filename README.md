# dedut

用一个 Telegram 用户账号监听 source，把单条消息或整组相册原生转发到三个互不相同的频道。保留原文和来源，不删除历史消息。

| 判断条件 | 目标 |
| --- | --- |
| 所有特征都没在成功历史中出现过 | oneshot |
| 任意一项特征命中历史 | repeat |
| 下载、解析、判重或转发异常，或没有可判重内容 | manual，附来源链接和错误说明 |

每张图片取 64 位 pHash，精确相等才命中（纯色等简单图片可能碰撞）。每个视频取完整文件的 SHA-256，重新编码可能不命中。整组正文和图片、视频说明按消息顺序拼接，去掉空白及常见不可见排版字符，做 Unicode NFC 规范化后取一次 SHA-256。空文字不生成特征，链接预览不算附件。

组内相同内容不会互相判重。oneshot 和 repeat 转发成功后都记住整组所有特征。例如先收到 A，再收到 A+B，最后收到 B，依次进入 oneshot、repeat、repeat。manual 不写入判重历史。

## Docker Compose 启动

1. 执行 `cp .env.example .env`，填写四个频道的 `-100…` ID 或公开 `@username`。账号需能读取 source、向三个目标发文及媒体。程序内置了 Telegram API ID 和 Hash。如需覆盖，请填写从 [my.telegram.org](https://my.telegram.org) 获取的 `TELEGRAM_API_ID` 和 `TELEGRAM_API_HASH`。旧版 `DEDUT_API_ID` 和 `DEDUT_API_HASH` 仍有效，优先使用非空的 `TELEGRAM_*` 配置。不要分享 `.env` 和登录会话。
2. 执行 `docker compose build`，然后执行 `docker compose run --rm dedut`，按提示输入手机号、验证码及两步验证密码。看到「开始监听」后按 Ctrl+C 退出。
3. 执行 `docker compose up -d`，用 `docker compose logs -f dedut` 查看运行情况。

首次启动从 source 末尾开始，不导入旧消息。每轮扫描后等 5 秒，末尾相册连续两次读取成员不变再处理。重启后从 SQLite 记录的位置补读离线消息。忽略服务通知，不追踪编辑和删除。

登录会话、判重历史和读取位置保存在 `dedut-data` 卷。仅运行一个实例，切换 source 需另用数据卷。媒体逐个下载到临时目录，计算完即清理，需留足最大单个文件的空间。

受保护的原件无法转发时，manual 仅收到错误和链接。若连报告也发不出去，程序保留读取位置，下轮重新处理。Telegram 发送和本地提交无法原子完成，中途退出或网络超时可能导致重复发送。

## 多架构镜像

推送到 `main` 或在 GitHub Actions 的 **Docker image** 中手动运行 `main` 时，工作流会将 `linux/amd64` 和 `linux/arm64` 镜像发布到 GHCR，标签为 `latest` 和 `sha-<短提交号>`。PR 和手动运行的其他分支只构建，不发布。

首次发布后，可将 `compose.yaml` 中的 `build: .` 替换为 `image: ghcr.io/svlic/dedut:latest`，并把启动步骤中的 `docker compose build` 换成 `docker compose pull`。Docker 会自动选择对应架构。若镜像为私有，需先执行 `docker login ghcr.io`。

## 本地测试

使用 Python 3.11+，执行 `python -m pip install -r requirements.txt` 和 `python -m unittest -v`。测试使用模拟 Telegram 客户端，无需登录。
