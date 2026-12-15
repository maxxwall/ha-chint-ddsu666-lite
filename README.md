# 正泰 DDSU666 单相电子式电能表 Home Assistant 集成（精简只读版）

通过 Modbus 读取正泰 DDSU666 导轨式单相电能表的本地集成，**无需云端、纯只读**。

本仓库是**精简只读版**（domain `chint_ddsu666_lite`），只读取测量与电能数据，不含任何写入方法，也不提供电能清零、变比、波特率、协议或时钟等可写实体。

> 需要电能清零、电压/电流变比、通信地址、协议切换、开关量输出或电表时钟设置？请使用配套的**完整版**独立仓库：`ha-chint-ddsu666`（domain `chint_ddsu666`）。两者 domain 不同，可同时安装、互不干扰。

## 功能

| 功能 | 支持 |
|---|---|
| 电压 / 电流 | ✅ |
| 有功 / 无功 / 视在功率 | ✅ |
| 功率因数 / 电网频率 | ✅ |
| 总有功电能（累计） | ✅ |
| 电能清零 / 变比 / 波特率 / 协议 / 开关量 / 时钟写入 | —（零写入） |
| 加载平台 | 仅 sensor |

## 安装

### 一键加入商店（Home Assistant 2026.12 及以上）

[![一键添加到 Home Assistant 商店](https://my.home-assistant.io/badges/marketplace_repository.svg)](https://my.home-assistant.io/redirect/marketplace_repository/?owner=maxxwall&repository=ha-chint-ddsu666-lite&category=integration)

Home Assistant **2026.11 起内置 Marketplace（商店），已取代 HACS**。点击上方徽章可直接跳转到你的 HA 实例，把本仓库加入商店并安装：

1. 点击徽章 → 确认把 `maxxwall/ha-chint-ddsu666-lite` 添加到商店
2. 进入 **设置 → Marketplace**，找到 **Chint DDSU666 Energy Meter (Lite)**，点「安装」
3. 若提示重启则重启 Home Assistant；多数情况安装完会直接弹出配置向导
4. 若未弹出，到 **设置 → 设备与服务 → 添加集成**，搜索「DDSU666 精简」

> 手动方式：设置 → Marketplace → 右上角「从链接添加」，填入 `https://github.com/maxxwall/ha-chint-ddsu666-lite`，类别选「集成」。

### HACS（Home Assistant 2026.10 及更早）

1. HACS → 集成 → 右上角 ⋮ → 自定义存储库
2. 填入 `https://github.com/maxxwall/ha-chint-ddsu666-lite`，类别选「集成」
3. 安装后重启 Home Assistant
4. 设置 → 设备与服务 → 添加集成 → 搜索「DDSU666 精简」

### 手动安装

把本仓库 `custom_components/chint_ddsu666_lite/` 复制到 HA 配置目录的 `custom_components/`，重启 Home Assistant。

依赖：`pymodbus>=3.5.0`（HA 会自动安装）。

## 配置

添加集成时选择连接方式：

- **Modbus TCP / 协议网关** — 网关侧设为 TCP Server，由网关把 RTU 帧转换为 Modbus TCP
- **串口服务器 (RTU over TCP)** — 网关设为 TCP Server + 透明传输，RS485 字节原样透传
- **本地串口 (RS485)** — 直接连接串口，可设波特率（默认 9600）、校验位（默认 N）、停止位、从站地址（默认 1）

添加时探测带首帧重试：每轮重建连接，规避 USB-RS485 / 串口服务器 / TCP 网关首帧丢失或拒连导致的误报，一次提交即可添加。运行期轮询遇连接失败同样会重建连接重试一次。

### 容器 / Docker 注意事项

本地串口方式下，若 HA 运行在容器内，必须把串口设备映射进容器并加入 `dialout` 组：

```yaml
services:
  homeassistant:
    devices:
      - /dev/ttyUSB0:/dev/ttyUSB0
    group_add:
      - dialout
```

改完需**重建容器**（`docker compose down && up -d`），单纯 restart 不会应用新的设备映射。

## 选项

精简版仅提供轮询间隔（毫秒，默认 1000，下限 100ms）与请求超时（秒，默认 5）。

## 寄存器参考

数据区（Float，2 words）：电压 `2000H`、电流 `2002H`、有功功率 `2004H`、无功 `2006H`、视在 `2008H`、功率因数 `200AH`、频率 `200EH`、总有功电能 `4000H`。基于正泰 DDSU666 说明书（2016 / 2023 版）。

## 版本

- `1.0.0` — 初始版本（精简只读）

## 生成说明

本集成由 **DeepSeek** 与 **WorkBuddy** 协作生成。
