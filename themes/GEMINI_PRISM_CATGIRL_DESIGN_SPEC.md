# Gemini 虹彩星猫（Prism Catgirl）跨应用主题配色与 UI 设计规范

> 本规范沉淀自 Antigravity 全屏主题 V15 实战打磨，专为 **Hermes**（Web UI / Electron / 桌面端 / TUI）打造同源、同血统的姐妹主题。
>
> **本机一手参考资产（Agent 可直接读取对照）：**
> - 双模视觉预览海报：`themes/gemini_prism_preview.png`
> - Antigravity 生产级参考样式（虹彩星猫）：`themes/antigravity-host-prism.css`
> - 可选姐妹主题参考样式（星云极光蓝粉紫）：`themes/antigravity-host-gradient.css`

---

## 1. 视觉美学与配色比例原则

灵感逐像素采样自 **Gemini 蓝发彩虹猫娘** 设定图：**晴空天蓝长发 × 纯白丝缎礼服 × 深靛蓝缎带 × 柔和薄荷/柠檬金/樱粉/薰衣草彩虹猫尾**。

为了做到“第一眼梦幻惊艳、连续看 8 小时不累眼”，严格遵守 **80 / 15 / 5 色彩分配法则**：

- **80% 呼吸基底**：深色用深靛蓝夜幕（`#101A3E` → `#1C204C` → `#2E1F4E`），浅色用晴空丝缎白（`#ECF4FF` → `#F5FAFF` → `#FBF7FF` → `#FFF1F8`），保证正文、代码和表格拥有高可读性与通透感。
- **15% 四角柔雾极光弥散**：仅在画布四角铺设大半径低饱和径向光晕（左上天蓝、右上薄荷、偏下柠檬星金、右下樱粉），绝不在屏幕正中堆砌高饱和色块干扰阅读。
- **5% 六色彩虹精致点睛**：将完整的六色虹彩渐变（天蓝 → 青碧 → 薄荷 → 柠檬金 → 樱粉 → 薰衣草）克制地用在**选中项左侧 3px 竖条、Switch 开启态、顶部/进度微光条、滚动条滑块**等细长焦点上。

---

## 2. 八大核心采样色锚点（Palette Anchors）

| 语义代号 | 中文名 | Hex 色值 | 深色模式角色 | 浅色模式角色 |
| --- | --- | --- | --- | --- |
| `sky-hair` | 晴空天蓝 | `#6E9FEE` / `#81B3F5` | 左上角极光、主按钮起色、选中高亮、链接与聚焦环 | 左上角轻晕、主按钮/胶囊起色、Info 语义色 |
| `aqua-glow` | 青碧星晕 | `#93D4EB` | 聚焦外光环（Halo）、高亮边框、彩虹第二色 | 柔和辅助底色、彩虹第二色 |
| `mint-mist` | 柔雾薄荷 | `#B6E3D3` | 右上角极轻氛围晕、彩虹第三色 | 右上角清新柔晕、悬停过渡中段色 |
| `star-gold` | 星芒柠檬金 | `#F5E8B1` | 右下偏中微暖星辉、Warning 语义色、彩虹第四色 | 浅底暖光提亮、主按钮中段流光 |
| `sakura-tail` | 樱粉虹尾 | `#E7A0BC` / `#F4ACCF` | 右下角星云主晕、强调色、主按钮收色、彩虹第五色 | 右下角柔粉晕、强调色（深一点可用 `#D874A4`） |
| `lavender-tip` | 薰衣草尾尖 | `#B492E0` | 用户消息气泡收色、彩虹第六色、次级高亮 | 用户气泡/标签过渡色、彩虹第六色 |
| `indigo-ribbon` | 深靛蓝缎带 | `#352E66` / `#43438D` | 基底暗面色相锚点（绝不用纯死黑 `#000`） | 正文墨水色基调（深蓝紫 `#2B2858`，比纯黑更温柔） |
| `silk-white` | 纯白丝缎 | `#F3F8FF` | 高对比正文与图标（`#EEF5FF` / `#F8FBFF`） | 浅色基底与输入框丝缎白底 |

---

## 3. 深浅双模完整 Design Tokens（CSS Variables）

> 以下为推荐的 **标准档（Standard）** 精确数值，可直接作为 CSS Custom Properties / Tailwind `@theme` 落地。

### 3.1 深色模式：星猫绀夜（Dark Mode）

```css
:root[data-theme="prism-dark"],
.dark {
  /* 基础底色与 4 层极光星云全屏背景 */
  --bg-base: #131838;
  --bg-canvas:
    radial-gradient(84% 78% at 5% 8%, rgba(110, 159, 238, 0.42), transparent 58%),
    radial-gradient(66% 62% at 88% 12%, rgba(182, 227, 211, 0.16), transparent 62%),
    radial-gradient(54% 48% at 72% 86%, rgba(245, 232, 177, 0.14), transparent 60%),
    radial-gradient(82% 76% at 95% 92%, rgba(228, 134, 198, 0.36), transparent 62%),
    linear-gradient(134deg, #101A3E 0%, #1C204C 48%, #2E1F4E 100%);

  /* 文本与图标（高对比，不刺眼） */
  --fg-primary: #EEF5FF;
  --fg-secondary: #B7C5E8;
  --fg-muted: #8494BE;
  --fg-on-accent: #F8FBFF;

  /* 表面层级（Surface Elevation — 越靠上层越扎实） */
  --surface-pane: rgba(14, 18, 46, 0.14);                                                         /* 主内容区轻薄水晶层 */
  --surface-card: rgba(22, 28, 66, 0.42);                                                         /* 常规信息卡片 */
  --surface-code: rgba(14, 18, 46, 0.58);                                                         /* 代码块底色（保证语法高亮清晰） */
  --surface-input: linear-gradient(135deg, rgba(20, 28, 64, 0.76), rgba(42, 30, 72, 0.76));       /* 输入框 / 搜索框 / Composer */
  --surface-popover: linear-gradient(135deg, rgba(22, 28, 66, 0.98), rgba(44, 30, 74, 0.98));     /* 弹窗 / 菜单 / Tooltip（高不透明防透字！） */
  --surface-dialog-side: linear-gradient(180deg, rgba(20, 26, 62, 0.78), rgba(38, 28, 68, 0.78)); /* 设置弹窗侧栏 */
  --surface-seg-track: rgba(20, 26, 62, 0.76);                                                    /* 分段开关底槽 */

  /* 交互态（按钮、选中、气泡、悬停） */
  --accent-pill: linear-gradient(135deg, rgba(64, 132, 236, 0.92), rgba(108, 128, 234, 0.90) 52%, rgba(188, 114, 216, 0.90));
  --accent-pill-hover: linear-gradient(135deg, rgba(86, 152, 252, 0.98), rgba(126, 146, 246, 0.96) 52%, rgba(216, 132, 234, 0.96));
  --nav-active: linear-gradient(135deg, rgba(110, 159, 238, 0.28), rgba(147, 212, 235, 0.16) 52%, rgba(231, 160, 188, 0.24));
  --bubble-user: linear-gradient(135deg, rgba(84, 146, 238, 0.34), rgba(180, 146, 224, 0.32));
  --hover-soft: linear-gradient(135deg, rgba(110, 159, 238, 0.16), rgba(182, 227, 211, 0.10) 50%, rgba(244, 172, 207, 0.15));
  --icon-btn-hover: linear-gradient(135deg, rgba(110, 159, 238, 0.30), rgba(182, 227, 211, 0.20) 52%, rgba(244, 172, 207, 0.28));

  /* 边框、光环与 6 色虹彩点睛 */
  --border-hairline: rgba(166, 208, 248, 0.14);
  --border-halo: rgba(147, 212, 235, 0.54);
  --focus-ring: 0 0 0 1px rgba(147, 212, 235, 0.58), 0 6px 24px rgba(110, 159, 238, 0.28);
  --rainbow-h: linear-gradient(90deg, #6E9FEE 0%, #93D4EB 22%, #B6E3D3 44%, #F5E8B1 64%, #F4ACCF 82%, #B492E0 100%);
  --rainbow-v: linear-gradient(180deg, #6E9FEE 0%, #93D4EB 24%, #B6E3D3 46%, #F5E8B1 66%, #F4ACCF 84%, #B492E0 100%);
  --selection-bg: rgba(129, 179, 245, 0.34);
  --scrollbar-thumb: linear-gradient(180deg, rgba(110, 159, 238, 0.50), rgba(182, 227, 211, 0.42) 50%, rgba(244, 172, 207, 0.48));

  /* 语义状态色（日志 / Badge / Toast / Diff） */
  --status-info: #7CB8F8;
  --status-success: #8CE0C4;
  --status-warning: #F5E29C;
  --status-error: #F47B9C;
}
```

### 3.2 浅色模式：晴空白缎（Light Mode）

```css
:root[data-theme="prism-light"],
.light {
  /* 基础底色与 4 层晴空白缎渐变画布 */
  --bg-base: #F2F7FF;
  --bg-canvas:
    radial-gradient(82% 76% at 5% 8%, rgba(110, 159, 238, 0.34), transparent 58%),
    radial-gradient(66% 60% at 88% 12%, rgba(182, 227, 211, 0.28), transparent 62%),
    radial-gradient(56% 50% at 68% 82%, rgba(245, 232, 177, 0.30), transparent 60%),
    radial-gradient(80% 74% at 96% 92%, rgba(231, 160, 188, 0.34), transparent 62%),
    linear-gradient(134deg, #ECF4FF 0%, #F5FAFF 36%, #FBF7FF 68%, #FFF1F8 100%);

  /* 文本与图标（深靛蓝墨色，柔和但对比度 > 9:1） */
  --fg-primary: #2B2858;
  --fg-secondary: #545685;
  --fg-muted: #7B80A8;
  --fg-on-accent: #262354;

  /* 表面层级 */
  --surface-pane: rgba(255, 255, 255, 0.42);
  --surface-card: rgba(255, 255, 255, 0.56);
  --surface-code: rgba(241, 246, 255, 0.76);
  --surface-input: rgba(255, 255, 255, 0.84);
  --surface-popover: linear-gradient(135deg, rgba(242, 248, 255, 0.98), rgba(254, 244, 252, 0.98));
  --surface-dialog-side: linear-gradient(180deg, rgba(232, 242, 255, 0.84), rgba(246, 238, 255, 0.84));
  --surface-seg-track: rgba(110, 159, 238, 0.16);

  /* 交互态 */
  --accent-pill: linear-gradient(135deg, rgba(110, 159, 238, 0.32), rgba(147, 212, 235, 0.30) 38%, rgba(245, 232, 177, 0.26) 68%, rgba(231, 160, 188, 0.32));
  --accent-pill-hover: linear-gradient(135deg, rgba(110, 159, 238, 0.44), rgba(147, 212, 235, 0.42) 38%, rgba(245, 232, 177, 0.38) 68%, rgba(231, 160, 188, 0.44));
  --nav-active: linear-gradient(135deg, rgba(110, 159, 238, 0.24), rgba(182, 227, 211, 0.18) 52%, rgba(231, 160, 188, 0.22));
  --bubble-user: linear-gradient(135deg, rgba(110, 159, 238, 0.20), rgba(180, 146, 224, 0.20));
  --hover-soft: linear-gradient(135deg, rgba(110, 159, 238, 0.13), rgba(182, 227, 211, 0.12) 50%, rgba(244, 172, 207, 0.13));
  --icon-btn-hover: linear-gradient(135deg, rgba(110, 159, 238, 0.24), rgba(182, 227, 211, 0.22) 52%, rgba(244, 172, 207, 0.24));

  /* 边框、光环与 6 色虹彩点睛（浅底略加深饱和度防发白） */
  --border-hairline: rgba(88, 128, 218, 0.17);
  --border-halo: rgba(92, 146, 232, 0.50);
  --focus-ring: 0 0 0 1px rgba(92, 146, 232, 0.54), 0 6px 22px rgba(110, 159, 238, 0.20);
  --rainbow-h: linear-gradient(90deg, #5288E8 0%, #58B8D8 24%, #6AC8A8 46%, #E8C054 68%, #DF7AA8 86%, #9E74DA 100%);
  --rainbow-v: linear-gradient(180deg, #5288E8 0%, #58B8D8 24%, #6AC8A8 46%, #E8C054 68%, #DF7AA8 86%, #9E74DA 100%);
  --selection-bg: rgba(129, 179, 245, 0.28);
  --scrollbar-thumb: linear-gradient(180deg, rgba(110, 159, 238, 0.44), rgba(140, 212, 194, 0.42) 52%, rgba(231, 160, 188, 0.44));

  /* 语义状态色 */
  --status-info: #467EE0;
  --status-success: #2EA37E;
  --status-warning: #C9911E;
  --status-error: #D84B78;
}
```

### 3.3 终端 / CLI / TUI 适配色表（若 Hermes 含终端界面）

适用于 Rich / Textual / Ink / Bubble Tea / 24-bit TrueColor 终端主题：

| 槽位 | 暗底终端（星猫绀夜） | 亮底终端（晴空白缎） | 用途 |
| --- | --- | --- | --- |
| `bg` | `#161B3E` | `#F3F7FF` | 主面板底色 |
| `panel_bg` | `#1E2450` | `#EBF3FF` | 卡片 / 状态栏 / 工具栏底色 |
| `fg` | `#EEF5FF` | `#2B2858` | 主正文 |
| `muted` | `#8494BE` | `#747AA6` | 时间戳 / 次要提示 / 边框辅助 |
| `primary` | `#6E9FEE` | `#4E82E4` | 品牌标头 / 命令名 / 焦点边框 |
| `secondary` | `#F4ACCF` | `#D874A4` | 高亮徽章 / Agent 标识 / 次级强调 |
| `accent_aqua` | `#93D4EB` | `#399EC4` | 路径 / 参数 / 工具调用标题 |
| `accent_mint` | `#B6E3D3` | `#2EA37E` | 成功态 / 完成勾选 |
| `accent_gold` | `#F5E8B1` | `#C48A18` | 思考中 / 警告 / 耗时提示 |
| `accent_lavender` | `#B492E0` | `#8B62CC` | 关键词 / 标签 / 用户输入前缀 |
| `danger` | `#F47B9C` | `#D84B78` | 报错 / 中止 / 危险确认 |

---

## 4. 标志性组件细节规范（一眼认出是同系列）

1. **选中导航项 / 当前对话行**：
   - 背景用 `--nav-active`，外框 `1px solid var(--border-halo)`，顶部加一缕极轻内高光 `inset 0 1px 0 rgba(255,255,255,0.14)`。
   - 左侧距边 `3px` 放一根 `3px × 60%` 圆角竖条，填 `--rainbow-v`（从天蓝过渡到青碧、薄荷、星金、樱粉、薰衣草），这是“虹彩星猫”最具辨识度的视觉签名。
2. **主按钮 & 选中分段胶囊**：
   - 填 `--accent-pill` + `1px solid var(--border-halo)`；悬停切 `--accent-pill-hover` 并点亮 `--focus-ring`。
   - 发送按钮 / 提交按钮可复用这套渐变胶囊，但**红色停止/取消按钮必须保留原语义红**，切勿染成蓝粉。
3. **输入框 / Composer**：
   - 填 `--surface-input`，常态 `1px solid var(--border-halo)`，聚焦 `:focus-within` 柔和点亮 `--focus-ring`。
4. **侧边栏行悬停操作图标（无框无缝原生风）**：
   - 切勿给操作按钮组硬包一个细窄边框胶囊，也不要盖一块不透明灰底矩形；
   - 让按钮直接浮在行渐变上，单颗按钮 `24×24px` 圆角 `6px`，悬停时亮 `--icon-btn-hover`；
   - 若标题过长会撞上右侧按钮，直接给标题文本元素本身加 `mask-image: linear-gradient(to right, #000 ..., transparent ...)` 做右侧 `22px` 透明羽化渐隐，这样不管行处于背景渐变的哪个色区，都 **0 色差、0 接缝**。
5. **三栏/顶栏通透一体化**：
   - 顶栏、侧边栏、右侧栏与外层布局壳体全部透明，让全屏 `--bg-canvas` 作为一整张完整无缝的画布贯通全窗；只给中间主内容区铺一层极轻的 `--surface-pane` + `1px solid var(--border-hairline)` 形成清爽层次。

---

## 5. 实战踩坑与高帧率避坑清单（务必遵守）

1. **全屏渐变必须独立 GPU 合成层（防高刷屏掉帧/CPU 飙升）**：
   - 把多层 `radial-gradient` 放在 `:root::before` 上，并加上 `position: fixed; inset: 0; z-index: -1; pointer-events: none; transform: translateZ(0); will-change: transform; contain: strict;`；`:root` 自身只放纯色兜底 `--bg-base`。
   - **绝对禁止**使用 `background-attachment: fixed`（会导致滚动逐帧软件重绘）。
2. **克制 `backdrop-filter: blur()`**：
   - 在聊天消息列表、代码块、侧边栏等高频滚动/流式输出区域，**不要加 `backdrop-filter: blur()`**——半透明双色渐变 + `1px` 柔光边框本身就有极佳水晶质感，同时能稳跑 120 FPS 且 GPU 占用接近 0。
3. **弹窗/菜单透明度宁实勿虚**：
   - 下拉菜单、右键菜单、Dialog、Tooltip、划词工具栏的底色不透明度必须保持在 `0.96–0.98`（`--surface-popover`），避免底下正文透上来导致重叠发糊。
4. **代码块只框圆角内卡，不套外层直角框**：
   - 如果代码块外有 `<pre>` 包裹内层圆角卡片 `<div>`，只给圆角卡片加 `--surface-code` 与 `1px solid var(--border-hairline)`，外层 `<pre>` 必须清透明，否则外面会多出一圈难看的直角外框。
5. **不污染语义状态色**：
   - 红色的 Stop / Delete 按钮、Git Diff 增删高亮、错误横幅保持清晰语义色，保证工具专业度。
