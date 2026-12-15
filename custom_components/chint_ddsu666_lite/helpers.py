"""Connection helpers for the Chint DDSU666 integration.

Build the correct pymodbus client for each of the three UI connection types:

* Modbus TCP (gateway / protocol converter)
* RTU over TCP (serial server, byte transparent)
* Local RS485 serial port
"""

from __future__ import annotations

from collections.abc import Mapping
import logging
from typing import Any

from pymodbus.client import AsyncModbusSerialClient, AsyncModbusTcpClient

from homeassistant.const import CONF_DEVICE, CONF_HOST, CONF_PORT
from homeassistant.core import HomeAssistant

from .const import (
    CONF_BAUDRATE,
    CONF_LINK_TYPE,
    CONF_PARITY,
    CONF_STOPBITS,
    CONF_TIMEOUT,
    DEFAULT_BAUDRATE,
    DEFAULT_PARITY,
    DEFAULT_PORT,
    DEFAULT_SERIAL_TCP_PORT,
    DEFAULT_STOPBITS,
    DEFAULT_TIMEOUT,
    LINK_SERIAL,
    LINK_SERIAL_TCP,
)

_LOGGER = logging.getLogger(__name__)


def _serial_params(data: Mapping[str, Any], timeout: float) -> dict[str, Any]:
    """Common pyserial parameters for the local serial / socket:// paths."""
    return {
        "baudrate": int(data.get(CONF_BAUDRATE, DEFAULT_BAUDRATE)),
        "parity": data.get(CONF_PARITY, DEFAULT_PARITY),
        "stopbits": int(data.get(CONF_STOPBITS, DEFAULT_STOPBITS)),
        "timeout": timeout,
    }


def _rtu_over_tcp(host: str, port: int, timeout: float) -> AsyncModbusTcpClient | None:
    """Run the RTU framer on a native asyncio TCP transport.

    ``socket://`` (pyserial) works, but its ``close()`` calls ``time.sleep(0.3)``,
    which Home Assistant flags as a blocking call inside the event loop and
    turns into a ``RuntimeError``. A TCP client with the RTU framer keeps the
    whole lifecycle async and sends bare RTU frames (with CRC) over the socket,
    which is exactly what a transparent serial server expects.

    Returns ``None`` when the installed pymodbus has no ``FramerType`` (older
    than 3.7); the caller then falls back to the ``socket://`` transport.
    """
    try:
        from pymodbus.framer import FramerType

        return AsyncModbusTcpClient(
            host,
            port=port,
            framer=FramerType.RTU,
            timeout=timeout,
        )
    except (ImportError, AttributeError, TypeError) as err:
        _LOGGER.debug("RTU framer over TCP unavailable, using socket://: %s", err)
        return None


def create_client(
    data: Mapping[str, Any],
) -> AsyncModbusTcpClient | AsyncModbusSerialClient:
    """Create a pymodbus async client from config entry data."""
    link_type = data.get(CONF_LINK_TYPE)
    timeout = float(data.get(CONF_TIMEOUT, DEFAULT_TIMEOUT))

    if link_type == LINK_SERIAL:
        return AsyncModbusSerialClient(
            port=data[CONF_DEVICE], **_serial_params(data, timeout)
        )

    if link_type == LINK_SERIAL_TCP:
        # RTU over TCP: byte-transparent serial server.
        port = int(data.get(CONF_PORT, DEFAULT_SERIAL_TCP_PORT))
        client = _rtu_over_tcp(data[CONF_HOST], port, timeout)
        if client is not None:
            return client
        return AsyncModbusSerialClient(
            port=f"socket://{data[CONF_HOST]}:{port}",
            **_serial_params(data, timeout),
        )

    # Default: Modbus TCP (also covers legacy entries with no link_type).
    return AsyncModbusTcpClient(
        data[CONF_HOST],
        port=int(data.get(CONF_PORT, DEFAULT_PORT)),
        timeout=timeout,
    )


async def async_close_client(hass: HomeAssistant, client: Any) -> None:
    """Close a Modbus client without blocking the event loop.

    pyserial's ``socket://`` handler sleeps 0.3s on close, so the call must run
    in an executor. Failures are logged and swallowed: cleanup must never mask
    the error that caused the disconnect.
    """
    if client is None:
        return
    try:
        await hass.async_add_executor_job(client.close)
    except Exception as err:  # noqa: BLE001 - never propagate on cleanup
        _LOGGER.debug("Ignoring error while closing Modbus client: %s", err)


def endpoint_id(data: Mapping[str, Any]) -> str:
    """Stable identifier for the physical link, used in the unique ID."""
    link_type = data.get(CONF_LINK_TYPE)
    if link_type == LINK_SERIAL:
        return f"serial:{data.get(CONF_DEVICE, '')}"
    if link_type == LINK_SERIAL_TCP:
        return f"serial_tcp:{data.get(CONF_HOST, '')}:{data.get(CONF_PORT, DEFAULT_SERIAL_TCP_PORT)}"
    return f"tcp:{data.get(CONF_HOST, '')}:{data.get(CONF_PORT, DEFAULT_PORT)}"
