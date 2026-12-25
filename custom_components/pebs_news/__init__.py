"""peBs News – Nachrichten zu eigenen Suchwörtern und alle Nachrichten aus dem Umkreis, ohne Bezahlartikel.

Karte ``custom:pebs-news-karte`` (wird automatisch auf allen Dashboards geladen).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import voluptuous as vol
from homeassistant.components import frontend, websocket_api
from homeassistant.components.http import StaticPathConfig
from homeassistant.config_entries import ConfigEntry, ConfigEntryState
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant, ServiceCall, ServiceResponse, SupportsResponse, callback
from homeassistant.exceptions import ServiceValidationError, Unauthorized
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.storage import Store
from homeassistant.helpers.typing import ConfigType

from .const import (
    DIENST_EINSTELLUNGEN,
    DIENST_QUELLE_AENDERN,
    DIENST_QUELLE_HINZUFUEGEN,
    DIENST_UMKREIS,
    DIENSTE,
    DOMAIN,
    KARTE_URL,
    NAME,
    SIGNAL_NEU,
    SPEICHER_SCHLUESSEL,
    SPEICHER_VERSION,
    STATIC_URL,
    WS_ABO,
    WS_ARTIKEL,
    WS_DATEN,
    WS_ORTSSUCHE,
)
from .kern import NewsKern
from .netz import NetzFehler

PLATFORMS = [Platform.BUTTON, Platform.SENSOR]
CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)
NUR_ADMIN = {DIENST_EINSTELLUNGEN, DIENST_QUELLE_AENDERN, DIENST_QUELLE_HINZUFUEGEN, DIENST_UMKREIS}
_DIENST_SCHEMA = vol.Schema({}, extra=vol.ALLOW_EXTRA)  # geprüft wird im Kern

type NewsConfigEntry = ConfigEntry[NewsKern]


def _geladen(hass: HomeAssistant) -> NewsKern | None:
    for eintrag in hass.config_entries.async_entries(DOMAIN):
        if eintrag.state is ConfigEntryState.LOADED:
            return eintrag.runtime_data
    return None


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Dienste und Websocket-Befehle einmalig anmelden (sie greifen auf den geladenen Eintrag zu)."""

    async def _ausfuehren(call: ServiceCall) -> ServiceResponse:
        kern = _geladen(hass)
        if kern is None:
            raise ServiceValidationError(f"{NAME} ist nicht eingerichtet oder noch nicht geladen.")
        if call.service in NUR_ADMIN and call.context.user_id:
            benutzer = await hass.auth.async_get_user(call.context.user_id)
            if not (benutzer and benutzer.is_admin):
                raise Unauthorized(context=call.context)
        return await kern.async_dienst(call.service, dict(call.data))

    for name in DIENSTE:
        hass.services.async_register(DOMAIN, name, _ausfuehren, schema=_DIENST_SCHEMA,
                                     supports_response=SupportsResponse.OPTIONAL)
    for befehl in (ws_daten, ws_artikel, ws_abonnieren, ws_ortssuche):
        websocket_api.async_register_command(hass, befehl)
    return True


def _kern_oder_fehler(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
                      ) -> NewsKern | None:
    kern = _geladen(hass)
    if kern is None:
        connection.send_error(msg["id"], "nicht_geladen", f"{NAME} ist nicht eingerichtet oder noch nicht geladen.")
    return kern


@websocket_api.websocket_command({vol.Required("type"): WS_DATEN})
@callback
def ws_daten(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    if kern := _kern_oder_fehler(hass, connection, msg):
        connection.send_result(msg["id"], kern.ansicht)


@websocket_api.websocket_command({vol.Required("type"): WS_ARTIKEL, vol.Required("artikel"): str})
@callback
def ws_artikel(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    if not (kern := _kern_oder_fehler(hass, connection, msg)):
        return
    try:
        connection.send_result(msg["id"], kern.artikel(msg["artikel"]))
    except ServiceValidationError as err:
        connection.send_error(msg["id"], "unbekannt", str(err))


@websocket_api.websocket_command({vol.Required("type"): WS_ABO})
@callback
def ws_abonnieren(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Meldet der Karte jede Änderung (die Karte holt dann die Daten neu)."""

    @callback
    def neu() -> None:
        connection.send_message(websocket_api.event_message(msg["id"], {"neu": True}))

    connection.subscriptions[msg["id"]] = async_dispatcher_connect(hass, SIGNAL_NEU, neu)
    connection.send_result(msg["id"])


@websocket_api.websocket_command({vol.Required("type"): WS_ORTSSUCHE, vol.Required("text"): str})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_ortssuche(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    if not (kern := _kern_oder_fehler(hass, connection, msg)):
        return
    try:
        connection.send_result(msg["id"], await kern.netz.ortssuche(msg["text"][:120]))
    except (NetzFehler, ValueError, KeyError) as err:
        connection.send_error(msg["id"], "fehler", f"Die Ortssuche hat nicht geklappt: {err}")


async def async_setup_entry(hass: HomeAssistant, entry: NewsConfigEntry) -> bool:
    kern = NewsKern(hass, entry)
    await kern.async_laden()
    entry.runtime_data = kern
    entry.async_on_unload(kern.async_stop)
    await _karte_anmelden(hass)
    entry.async_on_unload(lambda: _karte_abmelden(hass))
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    await kern.async_start()
    return True


async def async_unload_entry(hass: HomeAssistant, entry: NewsConfigEntry) -> bool:
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)


async def async_remove_entry(hass: HomeAssistant, entry: NewsConfigEntry) -> None:
    await Store(hass, SPEICHER_VERSION, SPEICHER_SCHLUESSEL).async_remove()


async def _karte_anmelden(hass: HomeAssistant) -> None:
    """Karte ausliefern und auf allen Dashboards laden (keine Dashboard-Ressource nötig)."""
    merker = hass.data.setdefault(DOMAIN, {})
    if not merker.get("statisch"):
        await hass.http.async_register_static_paths(
            [StaticPathConfig(STATIC_URL, str(Path(__file__).parent / "frontend"), True)]
        )
        merker["statisch"] = True
    frontend.add_extra_js_url(hass, KARTE_URL)
    merker["karte"] = True


def _karte_abmelden(hass: HomeAssistant) -> None:
    merker = hass.data.setdefault(DOMAIN, {})
    if merker.pop("karte", False):
        frontend.remove_extra_js_url(hass, KARTE_URL)
