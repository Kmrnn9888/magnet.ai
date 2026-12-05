# 安全策略

magnet.ai 会把下载来的东西**执行**在你机器上（`installer` / `ditto` / wine / 发布包里的脚本），
所以它自己的边界就是安全边界。请按下面这条线判断一个问题算不算漏洞：

**算**（请走私密渠道，不要开公开 issue）：

- 让一个动作越过 `install.inside()` 的目录闸：`..`、绝对路径、符号链接逃逸、
  `/Volumes` 之外的越界写入
- 让 AI 提案里的路径/后缀/动作绕过 `_clean_steps` 的过滤
- 命令注入：发布包的文件名、文件夹名、README 内容被拼进 shell 并执行
- 通过被投毒的索引器 / 磁力名字把代码送到 `run_sh` / `run_exe`
- 本机 HTTP 接口（`127.0.0.1:8125`）上的越权、CSRF、凭据泄露
- `~/.magnet-ai/config.json`（可能含 API key）被读取或外发

**不算**：

- 「它下载的东西本身是盗版 / 带木马」——这是使用者选择资源的问题，README 里已声明
- 签名不匹配的 pkg 能被装上（默认只记录不拦，`MAGNET_AI_REQUIRE_SIGNED_PKG=1` 才拦）
- 需要你先手动改 `~/.magnet-ai/learned.json` 才能触发的行为

## 怎么报

用 GitHub 的 [Private vulnerability reporting](https://github.com/Kmrnn9888/magnet.ai/security/advisories/new)
（Security → Report a vulnerability）。**不要**开公开 issue。

请附：

1. 复现步骤，能贴命令就贴命令
2. `magnet-ai-setup --json` 的输出（已脱敏）
3. 涉及的函数名（例如 `install._clean_steps`）

我会在 7 天内回应。修好之后在 advisory 里给你署名，除非你说不要。

## 支持的版本

只有最新版本收安全修复。这是单人维护的项目，不做 LTS。
