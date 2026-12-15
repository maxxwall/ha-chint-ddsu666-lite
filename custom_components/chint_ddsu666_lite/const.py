from datetime import datetime

DOMAIN = "chint_ddsu666_lite"

# 连接方式（UI 配置菜单）
LINK_TCP = "tcp"               # Modbus TCP（网关 / 协议转换器）
LINK_SERIAL_TCP = "serial_tcp"  # 串口服务器：RTU over TCP，字节透传 socket://
LINK_SERIAL = "serial"          # 本地 RS485 串口

# 连接配置键
CONF_LINK_TYPE = "link_type"
CONF_SLAVE = "slave"           # 沿用旧键名，兼容已有配置
CONF_BAUDRATE = "baudrate"
CONF_PARITY = "parity"
CONF_STOPBITS = "stopbits"
CONF_TIMEOUT = "timeout"

DEFAULT_PORT = 502
DEFAULT_SERIAL_TCP_PORT = 502
DEFAULT_SLAVE = 1
DEFAULT_SCAN_INTERVAL_MS = 1000
# 轮询下限按 DDSD1352 方案放宽到 100ms（原为 500ms），不再人为抬高最低限制。
MIN_SCAN_INTERVAL_MS = 100
MAX_SCAN_INTERVAL_MS = 60000
SCAN_INTERVAL_STEP_MS = 100
DEFAULT_TIMEOUT = 5

# 串口参数默认值（DDSU666 新款常见 9600/8/N/1）
DEFAULT_BAUDRATE = 9600
DEFAULT_PARITY = "N"
DEFAULT_STOPBITS = 1

BAUD_OPTIONS = (9600, 4800, 2400, 1200)
PARITY_OPTIONS = ("N", "E", "O")   # N=无校验, E=偶校验, O=奇校验
STOPBITS_OPTIONS = (1, 2)

# 写寄存器功能码：DDSU666 实测需用 FC16（0x10，写多寄存器），FC06 对清零等无效。
# 默认 16，若某些电表只认 06 可在集成选项里切换。
DEFAULT_WRITE_FUNCTION_CODE = 16
WRITE_FUNCTION_OPTIONS = {
    16: "功能码 16 (0x10, 写多寄存器) - DDSU666 推荐",
    6: "功能码 06 (0x06, 写单寄存器) - 部分设备适用",
}

# 编程参数
REG_UCODE = 0x0000
REG_REV = 0x0001
REG_CLEAR_E = 0x0002
REG_PROTOCOL = 0x0005
REG_ADDR = 0x0006
# 0007H/0008H 在正泰标准协议里标注为 RESERVED，仅带 CT 的变体表才可能用作
# 电压/电流变比；标准 DDSU666 上写入可能无效，故实体保留但标「慎改」。
REG_URAT = 0x0007
REG_IRAT = 0x0008
REG_BAUD = 0x000C      # BAud 编码：0=1200, 1=2400, 2=4800, 3=9600
# 000DH~0010H 在正泰标准协议表里标 RESERVED（标准表无 RTC、无校验位/停止位
# 寄存器，出厂固定 8N1，表体按键可切 8N2/8N1/8E1/8O1）。但部分新款/带 RTC 的
# 变体确实把 000EH~0010H 用作时钟，故保留定义，由运行时探测决定是否启用实体。
REG_SWITCH_OUT = 0x000D
REG_TIME_YEAR_MONTH = 0x000E   # 高字节年、低字节月
REG_TIME_DAY_HOUR = 0x000F     # 高字节日、低字节时
REG_TIME_MIN_SEC = 0x0010      # 高字节分、低字节秒

# 二次侧电量数据 (Float, 2 Words)
REG_VOLTAGE = 0x2000
REG_CURRENT = 0x2002
REG_POWER = 0x2004
REG_REACTIVE_POWER = 0x2006
REG_APPARENT_POWER = 0x2008
REG_POWER_FACTOR = 0x200A
REG_FREQ = 0x200E

# 电能二次侧数据 (Float, 2 Words)
REG_TOTAL_ENERGY = 0x4000


# ---- 可选时钟（仅带 RTC 的变体，标准表该区间为保留地址）----
CONF_CLOCK_MODE = "clock_mode"
CLOCK_MODE_AUTO = "auto"
CLOCK_MODE_ON = "on"
CLOCK_MODE_OFF = "off"

CONF_CLOCK_ENCODING = "clock_encoding"
CLOCK_ENCODING_BCD = "bcd"
CLOCK_ENCODING_HEX = "hex"


def _bcd_byte(value: int) -> int | None:
    """一位 BCD 字节转成整数；非法 BCD 返回 None。"""
    hi, lo = (value >> 4) & 0x0F, value & 0x0F
    if hi > 9 or lo > 9:
        return None
    return hi * 10 + lo


def _split_register(register: int, mapper) -> tuple[int, int] | None:
    """把寄存器拆成高/低两个字节并各自映射。"""
    hi = mapper((register >> 8) & 0xFF)
    lo = mapper(register & 0xFF)
    if hi is None or lo is None:
        return None
    return hi, lo


def _decode_with(registers: list[int], mapper) -> datetime | None:
    """用指定字节映射解一次，字段越界或日期非法则返回 None。"""
    ym = _split_register(registers[0], mapper)
    dh = _split_register(registers[1], mapper)
    ms = _split_register(registers[2], mapper)
    if not (ym and dh and ms):
        return None
    year, month = ym
    day, hour = dh
    minute, second = ms
    if year < 100:
        year += 2000
    if not (
        2000 <= year <= 2099
        and 1 <= month <= 12
        and 1 <= day <= 31
        and hour <= 23
        and minute <= 59
        and second <= 59
    ):
        return None
    try:
        return datetime(year, month, day, hour, minute, second)
    except ValueError:
        return None


def decode_clock(
    registers: list[int], preferred: str = CLOCK_ENCODING_BCD
) -> datetime | None:
    """把 3 个时钟寄存器解成 datetime，布局为 [年|月][日|时][分|秒]。

    BCD 与十六进制存在天然歧义（0x18 既可是 BCD 的 18，也可是十六进制的 24），
    因此两种都解，再按「年份最接近当前年」择优；仅在同样接近时才偏向
    ``preferred``。这样无需用户精确知道编码也能正确显示。
    """
    if len(registers) < 3:
        return None
    candidates: list[tuple[str, datetime]] = []
    for kind, mapper in (
        (CLOCK_ENCODING_BCD, _bcd_byte),
        (CLOCK_ENCODING_HEX, lambda b: b),
    ):
        decoded = _decode_with(registers, mapper)
        if decoded is not None:
            candidates.append((kind, decoded))
    if not candidates:
        return None
    if len(candidates) == 1:
        return candidates[0][1]
    now_year = datetime.now().year
    # 先看哪个年份更贴近当前年，只有在接近程度相同时才回退到用户偏好编码。
    candidates.sort(
        key=lambda item: (abs(item[1].year - now_year), item[0] != preferred)
    )
    return candidates[0][1]


def encode_clock(value: datetime, encoding: str = CLOCK_ENCODING_BCD) -> list[int]:
    """把 datetime 编成 3 个时钟寄存器，布局与 decode_clock 一致。"""

    def enc(part: int) -> int:
        if encoding == CLOCK_ENCODING_HEX:
            return part & 0xFF
        return ((part // 10) << 4) | (part % 10)

    return [
        (enc(value.year % 100) << 8) | enc(value.month),
        (enc(value.day) << 8) | enc(value.hour),
        (enc(value.minute) << 8) | enc(value.second),
    ]


def unit_kwarg(slave, method="read_holding_registers"):
    """兼容 pymodbus 各版本的从站参数名变化。

    pymodbus 2.x 用 unit，3.0~3.7 用 slave，3.8+ 改为 device_id。
    通过检查方法签名自动选择，避免 unexpected keyword argument 报错。
    """
    try:
        import inspect
        from pymodbus.client import AsyncModbusTcpClient
        params = inspect.signature(getattr(AsyncModbusTcpClient, method)).parameters
        for name in ("device_id", "slave", "unit"):
            if name in params:
                return {name: slave}
    except Exception:
        pass
    return {"device_id": slave}


def call_kwargs(slave, method="read_holding_registers", count=None, value=None, values=None):
    """构造 pymodbus 读/写方法的完整关键字参数，兼容所有版本。

    新版 pymodbus（HA 2026.x 内置）将 count / value / values 也改为 keyword-only，
    旧版则是 positional-or-keyword。统一用关键字传参可同时兼容两者。
    调用时只把 address 作为位置参数传入，其余全部走 **call_kwargs(...)。
    """
    kwargs = unit_kwarg(slave, method)
    if count is not None:
        kwargs["count"] = count
    if value is not None:
        kwargs["value"] = value
    if values is not None:
        kwargs["values"] = values
    return kwargs

