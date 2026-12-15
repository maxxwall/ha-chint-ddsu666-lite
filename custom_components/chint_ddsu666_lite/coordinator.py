"""Read-only data coordinator for the DDSU666 Lite integration.

纯只读：只轮询瞬时测量值与电能，不含任何写入方法、时钟探测或编程参数读取。
首帧丢失重试保留（DDSD1352 方案），覆盖本地串口 / 串口转 TCP / Modbus TCP 网关。
"""

import asyncio
import logging
import struct
from datetime import timedelta
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from .const import *
from .helpers import async_close_client, create_client

_LOGGER = logging.getLogger(__name__)

# 运行期首帧丢失重试：连接/超时/整块无响应时重建客户端重试一次。
_FIRST_FRAME_RETRY_DELAY = 0.3


def parse_float(registers):
    """将 2 个 16 位寄存器解析为 32 位浮点数 (默认 ABCD 字节序)"""
    if len(registers) < 2:
        return None
    packed = (registers[0] << 16) | registers[1]
    return struct.unpack('>f', struct.pack('>I', packed))[0]


class ChintDDSU666LiteCoordinator(DataUpdateCoordinator):
    def __init__(self, hass, entry):
        self._entry_data = entry.data  # 供首帧重试时重建客户端
        self.client = create_client(entry.data)
        self.slave = int(entry.data.get(CONF_SLAVE, DEFAULT_SLAVE))
        interval_ms = entry.options.get("scan_interval_ms", DEFAULT_SCAN_INTERVAL_MS)
        super().__init__(
            hass, _LOGGER, name=DOMAIN, update_interval=timedelta(milliseconds=interval_ms)
        )

    async def _async_update_data(self):
        """轮询一次；遇连接/超时/整块无响应时重建客户端重试一次。"""
        try:
            return await self._async_poll_once()
        except Exception as err:  # pylint: disable=broad-exception-caught
            _LOGGER.debug(
                "%s: 轮询无响应 %s（疑似首帧丢失），%.0fms 后重建连接重试",
                self.name, err, _FIRST_FRAME_RETRY_DELAY * 1000,
            )
            await async_close_client(self.hass, self.client)
            self.client = create_client(self._entry_data)
            await asyncio.sleep(_FIRST_FRAME_RETRY_DELAY)
            try:
                return await self._async_poll_once()
            except Exception as retry_err:  # pylint: disable=broad-exception-caught
                raise UpdateFailed(f"电能表无响应: {retry_err}") from retry_err

    async def _async_poll_once(self):
        if not self.client.connected:
            await self.client.connect()
        if not self.client.connected:
            raise UpdateFailed("无法连接到 Modbus 网关")

        data = {}
        try:
            # 瞬时数据 (0x2000 - 0x200F，共 16 个寄存器)
            res1 = await self.client.read_holding_registers(
                REG_VOLTAGE, **call_kwargs(self.slave, count=16)
            )
            if not res1.isError():
                data["voltage"] = parse_float(res1.registers[0:2])
                data["current"] = parse_float(res1.registers[2:4])
                data["power"] = parse_float(res1.registers[4:6])
                data["reactive_power"] = parse_float(res1.registers[6:8])
                data["apparent_power"] = parse_float(res1.registers[8:10])
                data["power_factor"] = parse_float(res1.registers[10:12])
                data["frequency"] = parse_float(res1.registers[14:16])

            # 总有功电能 (0x4000)
            res2 = await self.client.read_holding_registers(
                REG_TOTAL_ENERGY, **call_kwargs(self.slave, count=2)
            )
            if not res2.isError():
                data["total_energy"] = parse_float(res2.registers)

            # 关键块全无响应 → 交给外层重建连接重试
            if data.get("voltage") is None and data.get("total_energy") is None:
                raise UpdateFailed("瞬时数据与电能块均无响应")

            return data
        except UpdateFailed:
            raise
        except Exception as err:
            raise UpdateFailed(f"Modbus 通信错误: {err}")

    async def async_close(self) -> None:
        """Close the underlying Modbus connection (serial / TCP)."""
        await async_close_client(self.hass, self.client)
