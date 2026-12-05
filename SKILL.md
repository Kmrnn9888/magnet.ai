---
name: magnet-ai
description: 装好并跑起 magnet.ai（本机资源检索 + 安装器）。当用户想找资源、想装一个已经下载好的软件包，或者让你帮他把「能搜能装」的东西配起来时使用。
---

# magnet.ai

一个跑在本机 `127.0.0.1:8125` 的面板：一句话搜资源，或者把下载好的文件夹交给它装。
你的活是**把它配好并跑起来**，之后用户自己在页面上点。

## 动作顺序

**1. 装上**

装好的机器上（推荐，一行）：

```bash
pipx install magnet-ai
```

没有 pipx 就直接从仓库跑，后面所有命令把 `magnet-ai-setup` 换成
`python3 -m magnet_ai.setup`：

```bash
git clone https://github.com/Kmrnn9888/magnet.ai && cd magnet.ai
```

**2. 先体检，什么都别改**

```bash
magnet-ai-setup
```

它只读不写，输出三行：这台机器是什么、有没有下载器、有没有能用的 agent CLI、
推荐墙会怎么建。**看输出再决定下一步。**

**3. 按体检结果逐项处理**

- **下载器**：如果写「一个都没有」，先问用户一句「要不要我用 Homebrew 装个
  qBittorrent？」——得到同意才跑，没同意就跳过，不要自己装。
  ```bash
  magnet-ai-setup --install-downloader --no-catalog
  ```
  没有 Homebrew 就告诉他手动装 qBittorrent 或 Transmission，装完再跑一次体检。

- **装下载器**：`--install-app` 默认会顺手处理下载器——一个都没有就问一句要不要装
  qBittorrent，装上之后打开它的局域网接口。`--no-downloader` 可以整段跳过。

- **qBittorrent 的接口**：如果用户装了 qBittorrent，加一个 `--configure-qbittorrent`。
  它会退出 qB、改一行配置（只补缺的键，先存 `.bak`）、再把它打开，之后递种子走本机
  HTTP 接口，不再弹「添加种子」窗口。改配置要退出应用，所以别在用户正在下载时做。

- **AI**：体检会自己找 `claude` / `codex` / `gemini` / `opencode` / `hermes`。
  找到哪个就用哪个，**不要编造路径**。一个都没找到，就说明「不配也能用，只是中文
  一句话搜不到」，问他要不要填个 API key。

- **推荐墙**：`--apply` 会去搜二十多个 macOS 原生 App，要 2–4 分钟，
  中途别打断、别 Ctrl-C，断了就重跑。

**4. 一次配好，并装成 app**

```bash
magnet-ai-setup --apply --install-app
```

会写 `~/.magnet-ai/config.json`、搜出 `catalog.json`，然后把整个东西打包成
`/Applications/magnet.ai.app`（写不进去就落 `~/Applications`）。想顺带验一下那个
CLI 能不能回话，加 `--test-ai`。

**5. 打开**

```bash
open "/Applications/magnet.ai.app"
```

装完它就是个正常 app：双击就开，不弹终端、不占 Dock。用户以后从启动台点就行，
不需要再碰命令行。**起来了就别重复启动**，先
`curl -s -m 2 -o /dev/null http://127.0.0.1:8125/` 探一下。

已经装过 app 又想更新代码的，重跑一次 `magnet-ai-setup --install-app` 就换掉了；
不想留了跑 `magnet-ai-app --uninstall`。

## 体检输出怎么读

| 看到 | 说明 |
|---|---|
| `下载器：找到 X` | 好，下载那条路通了，不用动 |
| `AI：找到 Claude Code → /path` | 好，`--apply` 会写进 `ai.cmd` |
| `AI：本机没有…` | 正常。搜索仍可用，只是按原词匹配 |
| `推荐墙：装好了 N 个` | N 太少说明这台机器连不上直连源，或没索引器 |
| `没找到 wine 层` | 正常。装 Windows 版软件时才需要 CrossOver / Whisky |

## 不要做的事

- **没问过用户就 `--install-downloader`**：那是往他 `/Applications` 里装东西。
- **没问过用户就 `--apply` / `--install-app`**：会改他的 `~/.magnet-ai/`、往
  `/Applications` 里装 app。
- **打印 `~/.magnet-ai/config.json`**：里面有 API key。
- **改 `machine.json` / `learned.json`**：那是本机状态，改了就骗自己。
- **承诺推荐墙里的版本是新的**：那些来自公开 BT 源，经常是好几年前的老版本。
  用户要最新版，就让他去官网。

## 装完之后怎么用

- 搜索框：一句话，它翻成检索词 → 找 → 标出哪些跑不了 → 排好序。
- 点下载：交给本机下载器；一个都没有就复制磁力到剪贴板。
- 已经下好的文件夹：页面上走「AI 智能安装」，它会进文件夹看清结构，一步步装，
  装成功了记住这套手法。GUI 向导类的安装器仍然要用户自己点「下一步」。

## 如果你自己是支持 MCP 的客户端

不用读上面那一堆，直接把 `magnet-ai-mcp` 挂进配置，用它的四个工具：
`search_resources` / `add_to_downloader` / `install_folder` / `machine_info`。
做法和网页版完全一样，只是不用起服务。
