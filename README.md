# ccenv

使用 [CC Switch](https://github.com/farion1231/cc-switch) 配置，为每个终端窗口隔离 Claude Code 配置。

CC Switch 通常会重写全局的 `settings.json`，因此切换配置会影响*所有*已打开的 Claude Code 窗口。`ccenv` 则改为从 CC Switch 的 `cc-switch.db` 读取配置，构建一个隔离的 `CLAUDE_CONFIG_DIR`，注入该配置的环境变量并启动 Claude Code——全程不触碰你的全局配置。你可以同时打开多个窗口，各自使用不同的服务商。

## 工作原理

对于给定的服务商，`ccenv` 会：

1. 从 `cc-switch.db` 的 `providers` 表读取 `settings_config`。
2. 将该配置的 `env` 变量（`ANTHROPIC_BASE_URL`、`ANTHROPIC_AUTH_TOKEN`、`ANTHROPIC_MODEL` 等）注入到子进程。
3. 创建临时配置目录，并软链接共享状态（历史、插件、项目、任务等），使上下文得以延续。
4. 将该配置中非 `env` 的设置（statusLine、permissions、enabledPlugins 等）合并进临时目录的 `settings.json`。
5. 以指向临时目录的 `CLAUDE_CONFIG_DIR` 启动 `claude`，并在退出时清理临时目录。

你的全局 `~/.claude/settings.json` 永远不会被修改。

## 安装

需要 [uv](https://docs.astral.sh/uv/) 和 Python 3.12+。

```bash
git clone https://github.com/cp5670681/ccenv.git && cd ccenv
uv sync
```

### 从远程仓库直接安装（无需克隆）

不想克隆源码时，用 `uv tool install` 直接从远程仓库安装：

```bash
uv tool install git+https://github.com/cp5670681/ccenv.git
```

更新到最新代码。远程安装没有 PyPI 版本可供 `uv tool upgrade` 升级，且版本号不变时 `uv tool install` 会拒绝重装，需要加 `--force` 覆盖：

```bash
uv tool install --force git+https://github.com/cp5670681/ccenv.git
```

> 注意：`--editable` 需要本地源码路径，仅适用于克隆后本地安装。

### 安装为全局命令

用 `uv tool install`（uv 版的 pipx）把 `ccenv` 装成全局命令，装到隔离环境并生成可执行文件：

```bash
cd <repo-path>
uv tool install .
```

- 安装后可执行文件位于 `~/.local/bin/ccenv`。
- 开发时想让代码改动即时生效，用 `uv tool install --editable .`。

确认 `~/.local/bin` 在 PATH 中：

```bash
echo "$PATH" | tr ':' '\n' | grep -q "$HOME/.local/bin" && echo ok || echo "需要把 ~/.local/bin 加入 PATH"
```

验证安装：

```bash
ccenv --help
```

更新、卸载与重新安装：

```bash
uv tool upgrade ccenv    # 更新
uv tool uninstall ccenv  # 卸载
```

非 editable 安装后，修改了本地源码不会自动生效，需要重新安装。因为版本号没变，
`uv tool install` 会拒绝重装，需要加 `--force` 覆盖已安装的同版本工具：

```bash
uv tool install --force .                 # 一次性重装（普通安装）
uv tool install --editable . --force      # 换成 editable，改源码即时生效，之后不用再重装
```

替代方案：`pipx install .` 或 `pip install .`（装到系统 Python，不如 uv tool 干净）。

## 配置

将 `ccenv` 指向你的 CC Switch 数据库：

```bash
uv run ccenv config set-db /path/to/cc-switch.db
uv run ccenv config set-claude-dir /path/to/.claude   # 默认：~/.claude
uv run ccenv config show
```

在 WSL 上，CC Switch 数据库通常位于 Windows 侧，例如
`/mnt/c/Users/<you>/.cc-switch/cc-switch.db`。

## 用法

```bash
uv run ccenv            # 列出可用的服务商
uv run ccenv list       # 同上
uv run ccenv rcc        # 使用 "rcc" 配置启动 claude
uv run ccenv rcc --continue   # 额外参数透传给 claude
uv run ccenv rcc --dry-run    # 只展示将设置的内容，不启动
```

服务商名称之后的任何参数都会原样转发给 `claude`。

## 开发

```bash
uv run pytest          # 运行测试
```

## 许可证

MIT
