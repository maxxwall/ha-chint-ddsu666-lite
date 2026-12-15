"""Config flow for the Chint DDSU666 integration."""

from __future__ import annotations

from collections.abc import Mapping
import asyncio
import logging
from typing import Any, override

import probatio

from homeassistant.config_entries import ConfigFlow, ConfigFlowResult, OptionsFlow
from homeassistant.const import CONF_DEVICE, CONF_HOST, CONF_NAME, CONF_PORT
from homeassistant.core import callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.selector import (
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    SelectOptionDict,
    SelectSelector,
    SelectSelectorConfig,
    SerialPortSelector,
    TextSelector,
)

from .const import (
    BAUD_OPTIONS,
    CLOCK_ENCODING_BCD,
    CLOCK_ENCODING_HEX,
    CLOCK_MODE_AUTO,
    CLOCK_MODE_OFF,
    CLOCK_MODE_ON,
    CONF_BAUDRATE,
    CONF_CLOCK_ENCODING,
    CONF_CLOCK_MODE,
    CONF_LINK_TYPE,
    CONF_PARITY,
    CONF_SLAVE,
    CONF_STOPBITS,
    CONF_TIMEOUT,
    DEFAULT_BAUDRATE,
    DEFAULT_PARITY,
    DEFAULT_PORT,
    DEFAULT_SCAN_INTERVAL_MS,
    DEFAULT_SERIAL_TCP_PORT,
    DEFAULT_SLAVE,
    DEFAULT_STOPBITS,
    DEFAULT_TIMEOUT,
    DEFAULT_WRITE_FUNCTION_CODE,
    DOMAIN,
    LINK_SERIAL,
    LINK_SERIAL_TCP,
    LINK_TCP,
    MAX_SCAN_INTERVAL_MS,
    MIN_SCAN_INTERVAL_MS,
    PARITY_OPTIONS,
    SCAN_INTERVAL_STEP_MS,
    REG_REV,
    REG_TOTAL_ENERGY,
    REG_VOLTAGE,
    STOPBITS_OPTIONS,
    WRITE_FUNCTION_OPTIONS,
    call_kwargs,
)
from .helpers import async_close_client, create_client, endpoint_id

_LOGGER = logging.getLogger(__name__)

# 配置探测不像运行期 coordinator 那样持续轮询，首帧易丢失。
# 与 DDSD1352 方案一致：重试必须覆盖「建立连接」这一步——每轮都 create_client
# 拿一个全新客户端并重新 connect，绝不复用已经坏掉的连接/socket。
# 这等价于用户反复点提交，但在一次提交内自动完成，覆盖本地串口 / USB-RS485 /
# 串口转 TCP（RTU over TCP）/ Modbus TCP 网关的首帧丢失与拒连。
_PROBE_RETRIES = 3
_PROBE_RETRY_DELAY = 0.3
# 候选寄存器：任一个读到有效数据即判定连接成功。
# 电压 / 电能是 DDSU666 稳定可读的二次侧数据，软件版本作为兜底。
_PROBE_CANDIDATES = (REG_VOLTAGE, REG_TOTAL_ENERGY, REG_REV)

# SelectSelectorConfig validates options with a list schema in HA 2026.12;
# a tuple raises at selector construction and prevents the form from opening.
BAUD_SELECT = [
    SelectOptionDict(value=str(value), label=str(value)) for value in BAUD_OPTIONS
]
PARITY_LABELS = {"N": "无校验 (N)", "E": "偶校验 (E)", "O": "奇校验 (O)"}
PARITY_SELECT = [
    SelectOptionDict(value=value, label=PARITY_LABELS[value]) for value in PARITY_OPTIONS
]
STOPBITS_SELECT = [
    SelectOptionDict(value=str(value), label=str(value)) for value in STOPBITS_OPTIONS
]
FUNCTION_SELECT = [
    SelectOptionDict(value=str(code), label=label)
    for code, label in WRITE_FUNCTION_OPTIONS.items()
]
CLOCK_MODE_SELECT = [
    SelectOptionDict(value=CLOCK_MODE_AUTO, label="自动探测（推荐）"),
    SelectOptionDict(value=CLOCK_MODE_ON, label="强制启用"),
    SelectOptionDict(value=CLOCK_MODE_OFF, label="禁用"),
]
CLOCK_ENCODING_SELECT = [
    SelectOptionDict(value=CLOCK_ENCODING_BCD, label="BCD 编码（多数电表）"),
    SelectOptionDict(value=CLOCK_ENCODING_HEX, label="十六进制编码"),
]


def _slave_field() -> Any:
    return probatio.All(
        NumberSelector(
            NumberSelectorConfig(mode=NumberSelectorMode.BOX, min=1, max=247, step=1)
        ),
        probatio.Coerce(int),
    )


def _port_field() -> Any:
    return probatio.All(
        NumberSelector(
            NumberSelectorConfig(
                mode=NumberSelectorMode.BOX, min=1, max=65535, step=1
            )
        ),
        probatio.Coerce(int),
    )


def _slave_field_block(schema: dict[Any, Any]) -> None:
    """Slave id, shared by all three link types."""
    schema[probatio.Required(CONF_SLAVE, default=DEFAULT_SLAVE)] = _slave_field()


def _serial_byte_fields(schema: dict[Any, Any]) -> None:
    """RS485 byte parameters: only meaningful for a real local serial port.

    In the serial-server (RTU over TCP) case the gateway forwards bytes as-is
    and owns the baud rate / parity / stop bits, so exposing them in that form
    would only mislead the user.
    """
    schema[probatio.Required(CONF_BAUDRATE, default=str(DEFAULT_BAUDRATE))] = probatio.All(
        SelectSelector(SelectSelectorConfig(options=BAUD_SELECT)),
        probatio.Coerce(int),
    )
    schema[probatio.Required(CONF_PARITY, default=DEFAULT_PARITY)] = SelectSelector(
        SelectSelectorConfig(options=PARITY_SELECT)
    )
    schema[probatio.Required(CONF_STOPBITS, default=str(DEFAULT_STOPBITS))] = probatio.All(
        SelectSelector(SelectSelectorConfig(options=STOPBITS_SELECT)),
        probatio.Coerce(int),
    )


def _tcp_schema() -> probatio.Schema:
    return probatio.Schema(
        {
            probatio.Required(CONF_NAME, default="正泰 DDSU666 单相电能表 (精简版)"): TextSelector(),
            probatio.Required(CONF_HOST): TextSelector(),
            probatio.Required(CONF_PORT, default=DEFAULT_PORT): _port_field(),
            probatio.Required(CONF_SLAVE, default=DEFAULT_SLAVE): _slave_field(),
        }
    )


def _serial_tcp_schema() -> probatio.Schema:
    schema: dict[Any, Any] = {
        probatio.Required(CONF_NAME, default="正泰 DDSU666 单相电能表 (精简版)"): TextSelector(),
        probatio.Required(CONF_HOST): TextSelector(),
        probatio.Required(CONF_PORT, default=DEFAULT_SERIAL_TCP_PORT): _port_field(),
    }
    _slave_field_block(schema)
    return probatio.Schema(schema)


def _serial_schema() -> probatio.Schema:
    schema: dict[Any, Any] = {
        probatio.Required(CONF_NAME, default="正泰 DDSU666 单相电能表 (精简版)"): TextSelector(),
        probatio.Required(CONF_DEVICE): SerialPortSelector(),
    }
    _serial_byte_fields(schema)
    _slave_field_block(schema)
    return probatio.Schema(schema)


def _schema_for(link_type: str) -> probatio.Schema:
    if link_type == LINK_SERIAL:
        return _serial_schema()
    if link_type == LINK_SERIAL_TCP:
        return _serial_tcp_schema()
    return _tcp_schema()


async def _async_probe(hass: Any, data: Mapping[str, Any]) -> None:
    """Open the link and read a known register to validate the settings.

    重试覆盖「建立连接」：每一轮都用 create_client 新建客户端并重新 connect，
    而不是在同一个连接上反复读。modbus 客户端连接失败后不会在同一实例内自动
    重连，旧版只连一次、无重试，网关丢首帧/拒连时就报错，用户只能反复点提交。
    """
    slave = int(data.get(CONF_SLAVE, DEFAULT_SLAVE))
    last_error: Exception | None = None

    for attempt in range(1, _PROBE_RETRIES + 1):
        client = create_client(data)
        got_data = False
        try:
            if not await client.connect():
                raise HomeAssistantError("无法建立连接")
            for address in _PROBE_CANDIDATES:
                try:
                    result = await client.read_holding_registers(
                        address, **call_kwargs(slave, count=2)
                    )
                except Exception as err:  # pylint: disable=broad-exception-caught
                    last_error = err
                    _LOGGER.debug(
                        "DDSU666 Lite 探测寄存器 0x%04X 失败（第 %d/%d 次）: %s",
                        address, attempt, _PROBE_RETRIES, err,
                    )
                    continue
                if not result.isError() and len(result.registers) >= 2:
                    got_data = True
                    break
                last_error = HomeAssistantError(f"寄存器 0x{address:04X} 未返回有效数据")
        except HomeAssistantError as err:
            last_error = err
            _LOGGER.debug(
                "DDSU666 Lite 第 %d/%d 次连接探测失败: %s", attempt, _PROBE_RETRIES, err,
            )
        except Exception as err:  # pylint: disable=broad-exception-caught
            last_error = err
            _LOGGER.debug(
                "DDSU666 Lite 第 %d/%d 次连接探测异常: %s", attempt, _PROBE_RETRIES, err,
            )
        finally:
            # pyserial 的 socket:// 后端在 close() 里 sleep 0.3s，必须放到 executor，
            # 否则 HA 会判定为事件循环阻塞调用并抛 RuntimeError（掩盖真实错误）。
            await async_close_client(hass, client)

        if got_data:
            return
        if attempt < _PROBE_RETRIES:
            await asyncio.sleep(_PROBE_RETRY_DELAY)

    raise HomeAssistantError(f"电表未响应探测读取: {last_error}")


def _stringify_select_values(data: Mapping[str, Any]) -> dict[str, Any]:
    """Convert numeric select values back to strings for suggested values."""
    suggested = dict(data)
    for key in (CONF_BAUDRATE, CONF_STOPBITS):
        if key in suggested:
            suggested[key] = str(suggested[key])
    if "write_function_code" in suggested:
        suggested["write_function_code"] = str(suggested["write_function_code"])
    return suggested


class ChintDDSU666LiteConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle the DDSU666 setup flow."""

    VERSION = 1

    @override
    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask how the meter is connected."""
        return self.async_show_menu(
            step_id="user",
            menu_options=[LINK_TCP, LINK_SERIAL_TCP, LINK_SERIAL],
        )

    async def async_step_tcp(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Modbus TCP / protocol gateway."""
        return await self._async_step_link(LINK_TCP, user_input)

    async def async_step_serial_tcp(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """RTU over TCP (serial server)."""
        return await self._async_step_link(LINK_SERIAL_TCP, user_input)

    async def async_step_serial(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Local serial port."""
        return await self._async_step_link(LINK_SERIAL, user_input)

    async def _async_step_link(
        self, link_type: str, user_input: dict[str, Any] | None
    ) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            data = {CONF_LINK_TYPE: link_type, **user_input}
            try:
                await _async_probe(self.hass, data)
            except HomeAssistantError:
                errors["base"] = "cannot_connect"
            else:
                unique_id = f"{endpoint_id(data)}:{data.get(CONF_SLAVE, DEFAULT_SLAVE)}"
                await self.async_set_unique_id(unique_id)
                self._abort_if_unique_id_configured()
                return self.async_create_entry(
                    title=data[CONF_NAME],
                    data=data,
                    # 精简只读版：仅轮询间隔与超时，无写入 / 时钟选项。
                    options={
                        "scan_interval_ms": DEFAULT_SCAN_INTERVAL_MS,
                        CONF_TIMEOUT: DEFAULT_TIMEOUT,
                    },
                )

        return self.async_show_form(
            step_id=link_type,
            data_schema=_schema_for(link_type),
            errors=errors,
        )

    @override
    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Change the connection settings of an existing entry."""
        entry = self._get_reconfigure_entry()
        link_type = entry.data.get(CONF_LINK_TYPE, LINK_TCP)
        errors: dict[str, str] = {}
        if user_input is not None:
            data = {CONF_LINK_TYPE: link_type, **user_input}
            try:
                await _async_probe(self.hass, data)
            except HomeAssistantError:
                errors["base"] = "cannot_connect"
            else:
                unique_id = f"{endpoint_id(data)}:{data.get(CONF_SLAVE, DEFAULT_SLAVE)}"
                await self.async_set_unique_id(unique_id)
                self._abort_if_unique_id_mismatch()
                return self.async_update_reload_and_abort(entry, data=data)

        return self.async_show_form(
            step_id="reconfigure",
            data_schema=self.add_suggested_values_to_schema(
                _schema_for(link_type), _stringify_select_values(entry.data)
            ),
            errors=errors,
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: Any) -> OptionsFlow:
        """Return the options flow."""
        return ChintDDSU666LiteOptionsFlow()


class ChintDDSU666LiteOptionsFlow(OptionsFlow):
    """Polling and write-behaviour options."""

    @override
    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Show the options form."""
        if user_input is not None:
            return self.async_create_entry(data=user_input)

        entry = self.config_entry
        schema = probatio.Schema(
            {
                probatio.Required(
                    "scan_interval_ms", default=DEFAULT_SCAN_INTERVAL_MS
                ): probatio.All(
                    NumberSelector(
                        NumberSelectorConfig(
                            mode=NumberSelectorMode.BOX,
                            min=MIN_SCAN_INTERVAL_MS,
                            max=MAX_SCAN_INTERVAL_MS,
                            step=SCAN_INTERVAL_STEP_MS,
                        )
                    ),
                    probatio.Coerce(int),
                ),
                probatio.Required(CONF_TIMEOUT, default=DEFAULT_TIMEOUT): probatio.All(
                    NumberSelector(
                        NumberSelectorConfig(
                            mode=NumberSelectorMode.BOX, min=1, max=30, step=0.5
                        )
                    ),
                    probatio.Coerce(float),
                ),
            }
        )
        # 精简只读版：选项仅有轮询间隔与超时，无任何写入 / 时钟相关设置。
        current = {
            "scan_interval_ms": entry.options.get(
                "scan_interval_ms", DEFAULT_SCAN_INTERVAL_MS
            ),
            CONF_TIMEOUT: entry.options.get(CONF_TIMEOUT, DEFAULT_TIMEOUT),
        }
        return self.async_show_form(
            step_id="init",
            data_schema=self.add_suggested_values_to_schema(schema, current),
        )
