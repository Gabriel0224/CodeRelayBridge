# 新版 Codex 的本机连接 / Local connection for newer Codex

## 中文

本轮版本提供 CDP 接入。Codex 直接运行原程序，CRB 独立连接它；不需要 Remote Control 配对，也不使用系统辅助功能执行面板操作。账号切换仍由你原有的账号管理工具处理。

当前已验证 Codex 26.1120.41243、26.1120.50957、Windows 26.1120.6357.0。其他版本需另外验证，不能保证私有桌面模块保持不变。完整面板逐项验收仍在继续。

1. 给原 Codex 的独立启动入口追加 `--remote-debugging-address=127.0.0.1 --remote-debugging-port=0`。只运行原程序，不添加 CRB 启动包装。
2. 如果现有窗口没有这些参数，等任务空闲后正常退出，再用该入口打开一次。给已运行窗口追加参数不会补开接口。
3. 完成原 App 登录。停在登录页时，调试接口可连通，但对话不可正常使用。
4. 客户端默认自动检测并连接属于当前用户的本机 CDP 接口。CRB 先启动、Codex 后启动时，也会在接口就绪后切换，无需重启 Codex。已有显式 `"desktop_transport": "cdp"` 或 `"legacy"` 设置继续生效。不要用空白文件覆盖已有配对。

连接文件位于：

- Windows：`%LOCALAPPDATA%\CodexRelayClient\connections\codex.json`
- Linux：`~/.local/share/CodexRelayClient/connections/codex.json`
- macOS：`~/Library/Application Support/CodexRelayClient/connections/codex.json`

使用对应系统原生的快捷方式或启动命令设置参数。CRB 关闭后，Codex 仍可独立运行。不要把调试端口转发到公网；网页和其他电脑连接的是 CRB 服务端，客户端只连接本机回环接口。配对文件包含连接凭据，不要提交到仓库或 Issue。

## English

This release provides CDP access to the original Codex process. Codex runs directly; CRB connects independently. Panel operations do not require Remote Control pairing or accessibility automation. Account switching remains with your existing account-management tool.

Verified builds are 26.1120.41243, 26.1120.50957, and Windows 26.1120.6357.0. Other builds require separate validation because private desktop modules can change. The complete panel checklist is still being verified.

1. Add `--remote-debugging-address=127.0.0.1 --remote-debugging-port=0` to your independent launcher for the original executable.
2. If the running window lacks these arguments, wait until it is idle, quit normally, and reopen it once through that launcher. Starting another instance cannot retroactively enable its debugger.
3. Sign in normally. A reachable debugger does not make chats available while the App is on its sign-in page.
4. Client automatically discovers an existing local CDP endpoint owned by the current user. If Codex starts after CRB, Client switches when the endpoint becomes ready without restarting Codex. Explicit `"desktop_transport": "cdp"` or `"legacy"` settings remain respected. Do not replace an existing paired configuration with an empty file.

Configuration locations are listed above. Use the operating system's normal shortcut or launch command. Codex continues running independently when CRB is closed. Never expose or forward its debug port to the Internet. Browsers and other computers connect to CRB Server; Client connects only to the local loopback interface. Connection files contain credentials and must not be included in repositories or issue reports.
