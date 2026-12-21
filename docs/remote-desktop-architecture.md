# XWorkmate Remote Desktop 架构与资源规划规范

本文档定义 `ai-desktop-lab` 生态下远程桌面管理（RDM）、跨平台接入以及 `xworkmate-remote-desktop + AI desktop core` 的核心架构与资源基线。

---

## 1. 域名与服务入口规范

| 入口域名 | 定位 | 说明 |
| :--- | :--- | :--- |
| **`https://rdm.svc.plus/app/hosts`**<br>*(默认入口 `https://rdm.svc.plus`)* | **Remote-Desktop-Management Console** | 远程桌面管理控制台，统一纳管并展示所有注册在线的跨平台主机与桌面列表。 |
| **`https://desktop.svc.plus`** | **默认 WebRTC 远程桌面入口** | 默认宿主机桌面（`desktop-host`）的原生 WebRTC 交互界面入口。 |
| **`https://desktop-<name-id>.svc.plus`** | **独立远程桌面实例** | 代表一个具体的远程桌面节点，每个注册桌面分配唯一 `desktop_name_id`（如 `desktop-macbook-pro-4.svc.plus`、`desktop-win-agent.svc.plus`）。 |

- 网络数据面默认通过 **Xconnect**（远端主机部署 `xconnect-gateway`，本地端部署 `xconnect-one`）建立点对点零信任 WireGuard/XHTTP 加密互联通道。

---

## 2. 跨平台支持矩阵（Windows / Linux / macOS）

`xworkmate-remote-desktop` 采用统一协议与平台抽象层（`server/desktop/platform.go`），支持三大桌面操作系统并可原生交叉编译交付：

| 操作系统 | 屏幕捕获与编码 | 键鼠输入注入 | 剪贴板同步 | 窗口与进程管理 |
| :--- | :--- | :--- | :--- | :--- |
| **Linux** | `Xvfb` / X11 + GStreamer (`ximagesrc`) / FFmpeg (`x11grab`) | `xdotool` / `ydotool` | `xclip` / `xsel` | `wmctrl` / `xdotool` / `icewm` |
| **macOS** | AVFoundation (`screencapture` / `avfvideosrc`) | CoreGraphics `CGEvent` / AppleScript | `pbcopy` / `pbpaste` | AppleScript System Events |
| **Windows** | Win32 GDI / Desktop Duplication (`gdigrab` / `dshow`) | Win32 `SendInput` / PowerShell `SendKeys` | `clip.exe` / PowerShell | Win32 `EnumWindows` / PowerShell |

---

## 3. `xworkmate-remote-desktop + AI desktop core` 资源评估

*(注：以下评估默认 AI 推理走外部 LLM API / AI Aggregator 网关，不在桌面宿主机本地加载大语言模型权重。)*

### 3.1 基础组件常驻开销（基于 Debian 13 宿主机实测）

| 组件 | 常驻内存 (RSS) | 活跃峰值内存 | CPU 占用 (1 vCPU 基准) | 磁盘占用 |
| :--- | :--- | :--- | :--- | :--- |
| 极简 Linux OS | ~60 MB | ~100 MB | < 1% | ~400 MB |
| `Xvfb` (`1280x720x24`) | **~41.9 MB** | ~45 MB | ~1% | ~30 MB |
| `IceWM` + `DBus` | **~6.2 MB** | ~10 MB | < 1% | ~20 MB |
| `xworkmate-remote-desktop` | **~22.1 MB** | ~40 MB | 1% ~ 3% | ~16 MB |
| GStreamer `x264enc` (`720p`) | 0 MB *(空闲休眠)* | ~60 MB | 15fps: 25%~35%<br>30fps: 45%~65% | ~150 MB |
| `AI desktop core` (Agent 控制环) | ~50 MB ~ 80 MB | ~120 MB | 2% ~ 10% | ~150 MB |
| **基础底座小计（无浏览器）** | **~180 ~ 210 MB** | **~375 MB** | **30% ~ 75%** | **~800 MB** |

### 3.2 分场景规格选型

| 档位 | CPU / 内存 / 磁盘 | 适用场景 | 边界与说明 |
| :--- | :--- | :--- | :--- |
| **极限最低配** | **1 vCPU / 512 MB RAM** (+512 MB zram) / **4 GB** | 纯终端 / 轻量 X11 应用自动化 | **禁止启动 Chromium/Electron**，仅运行基础桌面与 API 驱动的轻量控制。 |
| **工程可用最低配** | **1 vCPU / 1 GB RAM** (+1 GB zram) / **8 GB** | 单标签精简浏览器 + 轻量 Web 自动化 | 必须开启 1 GB zram；限制分辨率 `1280×720@15fps`、禁用 GPU 加速；**无法运行本地 LLM**。 |
| **标准稳定推荐配** | **2 vCPU / 2 GB RAM / 20 GB SSD** | **7×24 生产稳定桌面**（浏览器 + AI 自动化） | **强烈推荐**：1 核专供视频编码 (`720p@30fps`)，1 核专供渲染与 AI 调度；峰值内存 ~1.4 GB，零 OOM 风险。 |
| **重度工作站配** | **4 vCPU / 4 GB RAM / 40 GB SSD** | Chrome + VS Code/IDE + 本地构建 | 满足重型 Electron IDE 与多标签网页并发开发调试。 |

### 3.3 稳定运行关键工程配置

1. **K8s / 容器 Pod 配额建议**：
   ```yaml
   resources:
     requests:
       cpu: "500m"
       memory: "1Gi"
     limits:
       cpu: "2000m"
       memory: "2Gi"
   ```
   *(4C8G 宿主机通过错峰调度与空闲休眠，可稳定托管 3~4 个独立 `desktop-<name-id>` 实例。)*
2. **避免 `/dev/shm` 溢出**：容器内运行 Chromium 必须添加 `--disable-dev-shm-usage` 或挂载 `512Mi` 内存卷至 `/dev/shm`。
3. **网络带宽基线**：`1280×720@30fps`（`1500k~2000k` 码率）单路活跃并发需 **2~3 Mbps** 上行带宽；静止画面自动降至 50~150 Kbps。
4. **健康检查**：使用 `:8090/healthz` 进行探活与自动重启保障。
