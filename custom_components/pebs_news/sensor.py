"""Sensor: Zahl der ungelesenen Artikel – für Kacheln und Automationen."""

from __future__ import annotations

from typing import Any

from homeassistant.components.sensor import SensorEntity, SensorStateClass
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN, NAME, SIGNAL_NEU, VERSION


def geraet(entry_id: str) -> DeviceInfo:
    return DeviceInfo(identifiers={(DOMAIN, entry_id)}, name=NAME, manufacturer="peBs", model="News",
                      entry_type=DeviceEntryType.SERVICE, sw_version=VERSION)


async def async_setup_entry(hass: HomeAssistant, entry: Any, async_add_entities: AddEntitiesCallback) -> None:
    async_add_entities([Ungelesen(entry.runtime_data, entry.entry_id)])


class Ungelesen(SensorEntity):
    _attr_has_entity_name = True
    _attr_should_poll = False
    _attr_translation_key = "ungelesen"
    _attr_icon = "mdi:newspaper-variant-outline"
    _attr_state_class = SensorStateClass.MEASUREMENT

    def __init__(self, kern: Any, entry_id: str) -> None:
        self._kern = kern
        self._attr_unique_id = f"{entry_id}_ungelesen"
        self._attr_device_info = geraet(entry_id)
        self.entity_id = f"sensor.{DOMAIN}_ungelesen"
        self._lesen()

    async def async_added_to_hass(self) -> None:
        self.async_on_remove(async_dispatcher_connect(self.hass, SIGNAL_NEU, self._neu))

    @callback
    def _neu(self) -> None:
        alt = (self._attr_native_value, self._attr_extra_state_attributes)
        self._lesen()
        if alt != (self._attr_native_value, self._attr_extra_state_attributes):
            self.async_write_ha_state()

    def _lesen(self) -> None:
        offen = [a for _, a in self._kern.sichtbar() if not a["gelesen"]]
        self._attr_native_value = len(offen)
        self._attr_extra_state_attributes = {
            "umkreis": sum(bool(a["orte"]) for a in offen),
            "themen": {t["name"]: sum(t["id"] in a["themen"] for a in offen) for t in self._kern.daten["themen"]
                       if t["allgemein"] and not t["ausschliessen"]},
            "neueste": [a["titel"][:120] for a in offen[:5]],
        }
