# antigravity-gemini-swarm-skin

Antigravity 全屏虹彩星猫渐变主题（V31 零卡顿极速版）与 Swarm 星猫娘 91 精灵一站式皮肤工具

中文 | [English](README.en.md)

[![Antigravity](https://img.shields.io/badge/Antigravity-v2.43.0-0078D4)](#核心特性)
[![Theme Engine](https://img.shields.io/badge/Theme%20Engine-V31%20Zero--Jank-66CCFF)](#核心特性)
[![Stars](https://img.shields.io/github/stars/LAN-TINA-WS/antigravity-gemini-swarm-skin?style=flat&color=E5C07B)](https://github.com/LAN-TINA-WS/antigravity-gemini-swarm-skin/stargazers)
[![Platform](https://img.shields.io/badge/Platform-Windows-0078D4)](#快速上手)
<br>
[![Python](https://img.shields.io/badge/Python-%3E%3D%203.9%20(Zero%20Deps)-3776AB)](#环境要求)
[![Sprites](https://img.shields.io/badge/Sprites-91%20WebP%20%C2%B7%2010.5%20MiB-D874A4)](#目录结构)
[![Accent](https://img.shields.io/badge/Accent-%2366CCFF-66CCFF)](#一键自动配置的-66ccff-淡蓝强调色)
[![i18n Compat](https://img.shields.io/badge/i18n-Antigravity--Chinese--Localization-4CBB17)](https://github.com/antigravity-cn-community/Antigravity-Chinese-Localization)
[![License](https://img.shields.io/badge/license-MIT-4CBB17)](LICENSE)

> **快速导航**：[实机效果展示](#实机效果展示) · [核心特性](#核心特性) · [快速上手](#快速上手) · [命令行操作](#方式二命令行一键操作) · [目录结构](#目录结构) · [设计规范](themes/GEMINI_PRISM_CATGIRL_DESIGN_SPEC.md) · [升级与免责声明](#版本升级与免责声明)

---

## 实机效果展示

### 浅色模式 · 虹彩星猫（Prism Light · 晴空白缎 × 樱粉虹尾）

![Prism Light Showcase](docs/showcase/prism-light.jpg)

### 深色模式 · 虹彩星猫（Prism Dark · 星猫绀夜 × 极光粉蓝）

![Prism Dark Showcase](docs/showcase/prism-dark.jpg)

### Swarm 星猫娘 91 精灵全家福（彩虹女王 + 12 色工蜂 · 6 态动态）

![Swarm Catgirl Sprites Gallery](docs/showcase/swarm-sprites-gallery.jpg)

### 一键自动配置的 `#66CCFF` 淡蓝强调色

应用「虹彩星猫（Prism）」主题时，脚本会同时在 CSS 注入层与 `~/.gemini/config/config.json` 中一键配置推荐底色、前景色与 `#66CCFF` 淡蓝强调色（自动留存原配置备份，卸载时无损恢复）：

<p align="center">
  <img src="docs/showcase/accent-66ccff.jpg" alt="One-click #66CCFF Accent Configuration" width="680" />
</p>

---

## 核心特性

1. **双招牌全屏主题 × 深浅自动联动**
   - **虹彩星猫（`prism`，默认推荐）**：天蓝白缎 × 粉金虹尾，标配 `#66CCFF` 淡蓝强调色与六色虹彩描边输入框 / 用户气泡。
   - **星云极光（`aurora`）**：深邃蓝粉紫星云暗夜 × 樱空晴雾浅色。
   - 支持 `subtle`（轻雾雅致）、`standard`（标准推荐）、`vivid`（浓郁饱满）三档氛围浓度，实时响应 Antigravity 深浅模式切换。
2. **零卡顿 120 FPS × 全组件精修（实测至 Antigravity `2.43.0`）**
   - 独立固定 GPU 合成画布背景层，全篇 **0 `:has()`、0 `backdrop-filter: blur`、0 全局 `[class*=]` 扫描**。
   - 零接缝 `mask-image` 对话滚动区渐隐（彻底消除底部与顶部不透明渐变遮罩条）。
   - 上下文用量小圆环 5 色虹彩渐变内弧 + 模型配额水晶仪表盘。
   - 完整适配双段发送胶囊（`.agy-split-send`）、CUA 实时窗口面板、内置音视频播放器、节庆浮卡、自动化卡片与 Browser-Hole 透明穿透。
3. **Swarm 看板星猫娘 91 精灵皮肤 & `/swarm` 指令头像**
   - 彩虹星猫女王协调者 + 12 色星猫工蜂，全 6 态（`working`、`waiting`、`resting`、`needs_you`、`stuck`、`done`）共 91 个 144px 透明通道 WebP / PNG 动画精灵。
   - 看板顶栏支持实时一键切换 **Gemini 娘 / 原版像素蜂** 与 **虹彩 / 极光** 配色，同时同步替换 `/swarm` 斜杠指令头像与独立插件 `gemini-swarm`。
4. **100% 兼容汉化补丁 × 三重不可变安全备份**
   - 与 [Antigravity-Chinese-Localization](https://github.com/antigravity-cn-community/Antigravity-Chinese-Localization) 无损共存，无论是先汉化再换肤，还是无损剥离皮肤，都不会破坏已有汉化补丁。
   - 每次修改前自动锁定 `app.asar`、内置 Swarm 16 文件、`/swarm` 技能与 `config.json` 原配置备份，自带 SHA-256 校验与跨版本防误刷保护。
   - Antigravity 运行中绝不强行覆写文件，而是预打包验真后生成一键重启替换脚本。

---

## 快速上手

### 环境要求

- **操作系统**：Windows 10 / 11，已安装 Google Antigravity（支持 `2.38.0` – `2.43.0`）。
- **Python**：Python 3.9+（**零第三方依赖**，内置预优化 91 精灵资源包，无需 `pip install Pillow`）。
- **Node.js**：用于构建 Swarm 插件后的语法完整性自检（`node --check`）。

### 方式一：图形化控制中心（推荐）

克隆或下载仓库后，直接双击根目录的 [`打开皮肤控制中心.bat`](打开皮肤控制中心.bat)（或在终端运行 `python skin_control_center.py`）：

1. 在「**全家桶 & Swarm 娘化皮肤**」页点击 **「一键全套应用：娘化面板 + 主界面星云渐变」**（默认已选 **虹彩星猫 `prism`** + **自动同步 `#66CCFF` 强调色**）。
2. 如 Antigravity 正在运行，按弹窗提示点击「是」即可自动替换 `app.asar` 并重启生效（约 3 秒）。
3. 随时可点击 **「一键全套还原」** 或 **「无损移除渐变（保留你的汉化补丁）」** 无痕恢复原版。

### 方式二：命令行一键操作

```bash
# 1. 查看当前环境、备份与强调色状态
python skin_control_center.py --status

# 2. 应用 Swarm 星猫娘皮肤 + /swarm 头像（默认 prism 虹彩星猫）
python skin_control_center.py --apply-builtin --theme prism
python skin_control_center.py --sync-plugin --theme prism

# 3. 注入主界面全屏渐变 V31 并一键同步 #66CCFF 强调色
python host_theme_injector.py --apply standard --theme prism

# 4. 仅一键同步 #66CCFF 强调色到 ~/.gemini/config/config.json（不动 app.asar）
python host_theme_injector.py --sync-accent --theme prism

# 5. 运行沙盒无损自测（绝不修改现网 app.asar 与 config.json）
python host_theme_injector.py --self-test

# 6. 校验全部备份 SHA-256 完整性
python skin_control_center.py --verify-backup

# 7. 无损移除主界面渐变（保留汉化补丁并还原原始强调色）
python host_theme_injector.py --remove
```

---

## 目录结构

```text
antigravity-gemini-swarm-skin/
├── 打开皮肤控制中心.bat          # Windows 便携一键启动器（自动定位当前目录）
├── skin_control_center.py       # Tkinter 一站式控制中心（GUI + CLI）
├── host_theme_injector.py       # Antigravity 主界面 V31 注入器与 #66CCFF 同步引擎
├── palette_tokens.py            # Prism / Aurora 双主题单一真相色板与外观 Seeds
├── build_skin.py                # Swarm 插件构建器、不可变备份与零依赖精灵部署
├── patch_backend.py             # Swarm 后端补丁（Windows 文件锁容错、LRU 与路径兼容）
├── patch_frontend.py            # Swarm 前端面板补丁（主题同步与滚动优化）
├── patch_hive.py                # Swarm 蜂巢画布补丁（星猫精灵状态机与双色板）
├── assets/
│   ├── logo.png                 # 星猫娘高清头像（插件与 /swarm 图标）
│   └── sprites_ready/           # 预优化 91 精灵 WebP + PNG 运行时资源包（~10.5 MiB）
├── themes/                      # 自定义 CSS 模板与设计规范（见 GEMINI_PRISM_CATGIRL_DESIGN_SPEC.md）
├── docs/showcase/               # 实机效果展示截图
├── README.md                    # 中文文档
├── README.en.md                 # English documentation
└── LICENSE                      # MIT 开源协议
```

---

## 版本升级与免责声明

- **Antigravity 更新后**：官方大版本升级会覆盖 `app.asar` 与内置 Swarm。升级后重新运行一次「一键全套应用」，脚本会自动归档旧备份、锁定新版本原版备份并重新注入；如搭配汉化使用，建议先完成汉化再重新应用皮肤。
- **版权说明**：本仓库**不包含**任何 Google Antigravity 官方二进制文件、原版 `app.asar` 或官方 Swarm 源码；所有补丁均在用户本机基于其已合法安装的 Antigravity 本地文件动态生成，仅用于个人界面自定义与学习交流。
- **开源协议**：本项目基于 [MIT License](LICENSE) 开源。
