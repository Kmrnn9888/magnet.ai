# 变更记录

## 0.6.0

发布就绪与执行层加固。没有新功能，都是「能不能让人放心用」的问题。

### 打包 / 发布

- `pyproject.toml` 现代化：`setuptools>=77`、PEP 639 的 `license = "MIT"` +
  `license-files`、`dev` extra、`[tool.setuptools.packages.find]`、包的 exclude 规则。
- 版本号只有一个来源：`magnet_ai.__version__` 从已安装的发行版元数据读，
  `bundle.py` 不再自己写死一份。
- 新增 `.github/workflows/ci.yml`（macos-13/14/15 × py3.9/3.12/3.13）和
  `.github/workflows/publish.yml`（tag 触发、PyPI Trusted Publishing、tag 与
  pyproject 版本一致性校验）。
- `pyproject` 的 Changelog 链接指向本文件，不再指向空的 releases 页。

### 测试（从 0 到 61 条）

- `tests/test_rules.py`：判定语义固化，含「`no` 的结论不能被种子数冲掉」的回归。
- `tests/test_install_gate.py`：白名单 / 路径逃逸 / 符号链接逃逸 / 后缀不符 /
  dry-run 不碰磁盘 / 失败即停 / 启发式兜底。
- `tests/test_paths.py`：数据目录解析、旧目录一次性迁移、只读不建目录。
- `tests/test_packaging.py`：四个命令入口、`index.html` 在包里、版本一致、
  **不再有模块硬编码旧目录**。
- `tests/test_smoke.py`：真实跑 `magnet-ai-setup --json`、MCP 握手、`bundle` 打包。

### 状态目录

- 新增 `magnet_ai/paths.py`，所有状态路径收口到一处；默认 `~/.magnet-ai`，
  可用 `MAGNET_AI_HOME` 覆盖。
- `~/.radar` 首次运行时拷贝迁移（拷贝，不是搬走：老 .app 还指着旧目录），
  留 `.migrated-from-radar` 标记，重复运行不会覆盖新文件。
- 搜索缓存 / 会话库从包目录里挪出来（原来写进 `site-packages`，升级即丢）。
- `~/RadarReleases` 保留在发布文件夹搜索路径里，升级中的人还能找到刚下完的东西。

### 修掉的 bug

- `rules.judge()` 的结论会被后面的检查覆盖：内核反作弊 + 种子少的条目报的是
  「种子太少」，真正的原因丢了。现在原因累加，`no` 不可被弱检查降级。
- 破解组（CPY / CODEX / PLAZA / RUNE / Razor1911）原来在「好东西」标签表里，
  现在单列 `RELEASE_GROUP`——是事实标签，不是推荐。
- `python3 -m magnet_ai.setup` 声称「只读不写」，实际上无条件写了
  `machine.json`。现在不带 `--apply` 一个字节都不写。
- `mcp.py` 的 `search_resources` 读的是不存在的键 `notes`，`why` 永远为空。
- MCP 注册说明还指向 `python3 /绝对路径/mcp.py`（相对导入早就不能那样跑了）。

### 执行层加固

- 新增 `install.inside()`：`realpath` 之后的目录包含检查，补上「包内符号链接指向
  包外」这个真正的逃逸口；`_clean_steps`、`install_pkg`、`open` 都过这一关。
- 动作预演：`run_step(..., dry_run=True)` / `run_all(..., dry_run=True)`，MCP 的
  `install_folder` 增加 `dry_run` 参数；预演打印真实 argv。
- `.pkg` 装之前 `pkgutil --check-signature`，签名主体写进日志；
  `MAGNET_AI_REQUIRE_SIGNED_PKG=1` 可硬性拒绝未签名包。
- `.dmg` 只读挂载（`-readonly -noautoopen`）。
- 脚本类补丁不再经过 `/bin/sh -c` 拼字符串，直接执行文件。
- `magnet-ai-setup --json` 输出机器可读的体检结果（报 bug 用）。
- `bootstrap.py`（0.5.0 的首启动装下载器）也走 `paths`，进度文件落在
  `~/.magnet-ai/bootstrap.json`，不再是写死的 `~/.radar/`。

### 文档

- README 删掉跑不通的 `pipx install magnet-ai`（包还没上 PyPI，已注明状态），
  补上安全边界、开发方式、免责声明，`~/.radar` 全量更新为 `~/.magnet-ai`。

## 0.5.0

- 第一次打开时顺手把下载器装好：`--install-app` 会调 `magnet_ai.bootstrap`，
  没有下载器就问一句、装 qBittorrent、打开局域网接口；进度写进 `bootstrap.json`，
  页面轮询 `/api/bootstrap` 显示一行字。`--no-downloader` 整段跳过。
- 0.6.0 起那份进度文件跟着状态目录走（`~/.magnet-ai/bootstrap.json`）。

## 0.4.0

- qBittorrent 自动配置：WebUI 交接，不再 `open magnet:`。
- 品牌统一为 magnet.ai（0.3.1 起），新增 MCP server、`magnet_ai` 包化、
  四个 console script。
