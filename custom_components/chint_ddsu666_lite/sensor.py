from homeassistant.components.sensor import (
    SensorEntity,
    SensorDeviceClass,
    SensorStateClass,
)
from homeassistant.helpers.entity import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from .const import DOMAIN

SENSOR_TYPES = {
    "voltage": {"name": "电压", "unit": "V", "device_class": SensorDeviceClass.VOLTAGE, "precision": 1},
    "current": {"name": "电流", "unit": "A", "device_class": SensorDeviceClass.CURRENT, "precision": 3},
    # kW 保留 4 位小数 = 0.1 W 分辨率，与表显「123.4 W」一致。
    # 3 位小数只能到 1 W，会把 0.1234 kW 截成 0.123 kW（123 W）。
    "power": {"name": "有功功率", "unit": "kW", "device_class": SensorDeviceClass.POWER, "precision": 4},
    "reactive_power": {"name": "无功功率", "unit": "kvar", "device_class": SensorDeviceClass.REACTIVE_POWER, "precision": 4},
    "apparent_power": {"name": "视在功率", "unit": "kVA", "device_class": SensorDeviceClass.APPARENT_POWER, "precision": 4},
    # power_factor 的 device_class 只接受「无单位」或「%」；cosφ 不是合法单位。
    "power_factor": {"name": "功率因数", "unit": None, "device_class": SensorDeviceClass.POWER_FACTOR, "precision": 3},
    "frequency": {"name": "电网频率", "unit": "Hz", "device_class": SensorDeviceClass.FREQUENCY, "precision": 2},
    "total_energy": {"name": "总有功电能", "unit": "kWh", "device_class": SensorDeviceClass.ENERGY, "state_class": SensorStateClass.TOTAL_INCREASING, "precision": 2},
}

async def async_setup_entry(hass, entry, async_add_entities):
    coordinator = hass.data[DOMAIN][entry.entry_id]
    entities = [ChintLiteSensor(coordinator, entry, key) for key in SENSOR_TYPES]
    async_add_entities(entities)

class ChintLiteSensor(CoordinatorEntity, SensorEntity):
    def __init__(self, coordinator, entry, sensor_type):
        super().__init__(coordinator)
        self.sensor_type = sensor_type
        self._attr_name = SENSOR_TYPES[sensor_type]["name"]
        self._attr_unique_id = f"{entry.entry_id}_{sensor_type}"
        self._attr_native_unit_of_measurement = SENSOR_TYPES[sensor_type]["unit"]
        self._attr_device_class = SENSOR_TYPES[sensor_type].get("device_class")
        if "state_class" in SENSOR_TYPES[sensor_type]:
            self._attr_state_class = SENSOR_TYPES[sensor_type]["state_class"]
        self._attr_suggested_display_precision = SENSOR_TYPES[sensor_type]["precision"]
        
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name=entry.title,
            manufacturer="正泰 (Chint)",
            model="DDSU666 单相电子式电能表 (精简只读版)",
        )

    @property
    def native_value(self):
        val = self.coordinator.data.get(self.sensor_type)
        return round(val, self._attr_suggested_display_precision) if val is not None else None
