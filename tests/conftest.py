"""Kleine Attrappen für die genutzten Home-Assistant-Schnittstellen (Tests laufen ohne Home Assistant)."""

import asyncio
from datetime import datetime, timezone
from pathlib import Path
import sys
import types
from types import SimpleNamespace

import pytest

WURZEL = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(WURZEL))
PAKET = WURZEL / "custom_components" / "pebs_news"
JETZT = datetime(2026, 12, 24, 18, 0, tzinfo=timezone.utc)


def modul(name, **inhalt):
    teile = name.split(".")
    for i in range(1, len(teile) + 1):
        n = ".".join(teile[:i])
        if n not in sys.modules:
            m = types.ModuleType(n)
            m.__path__ = []
            sys.modules[n] = m
            if i > 1:
                setattr(sys.modules[".".join(teile[:i - 1])], teile[i - 1], m)
    for k, v in inhalt.items():
        setattr(sys.modules[name], k, v)


class HomeAssistantError(Exception):
    pass


class ServiceValidationError(HomeAssistantError):
    pass


class Store:
    ablage = {}

    def __class_getitem__(cls, _):
        return cls

    def __init__(self, hass, version, schluessel):
        self.s = schluessel

    async def async_load(self):
        return self.ablage.get(self.s)

    async def async_save(self, daten):
        self.ablage[self.s] = daten

    def async_delay_save(self, funktion, sek=0):
        self.ablage[self.s] = funktion()


class ConfigEntry:
    def __class_getitem__(cls, _):
        return cls

    def __init__(self):
        self.aufgaben = []

    def async_create_background_task(self, hass, ziel, name):
        self.aufgaben.append(asyncio.ensure_future(ziel))


class ClientError(Exception):
    pass


modul("aiohttp", ClientError=ClientError, ClientTimeout=lambda total: total)
modul("voluptuous", Schema=lambda *a, **k: None, Required=str, ALLOW_EXTRA=1)
modul("homeassistant.config_entries", ConfigEntry=ConfigEntry, ConfigEntryState=SimpleNamespace(LOADED=1))
modul("homeassistant.const", Platform=SimpleNamespace(BUTTON="button", SENSOR="sensor"))
modul("homeassistant.core", HomeAssistant=object, ServiceCall=object, ServiceResponse=object, callback=lambda f: f,
      SupportsResponse=SimpleNamespace(OPTIONAL=1))
modul("homeassistant.exceptions", HomeAssistantError=HomeAssistantError, Unauthorized=HomeAssistantError,
      ServiceValidationError=ServiceValidationError)
_immer = lambda *a, **k: (lambda f: f)  # noqa: E731
modul("homeassistant.components.websocket_api", websocket_command=_immer, require_admin=lambda f: f,
      async_response=lambda f: f, ActiveConnection=object)
modul("homeassistant.components.frontend")
modul("homeassistant.components.http", StaticPathConfig=object)
modul("homeassistant.helpers.config_validation", config_entry_only_config_schema=lambda d: None)
modul("homeassistant.helpers.typing", ConfigType=dict)
modul("homeassistant.helpers.dispatcher", async_dispatcher_send=lambda *a: None, async_dispatcher_connect=None)
modul("homeassistant.helpers.storage", Store=Store)
modul("homeassistant.helpers.aiohttp_client", async_get_clientsession=lambda hass: hass.netz)
modul("homeassistant.helpers.event", async_track_time_interval=lambda *a: lambda: None)
modul("homeassistant.util.dt", utcnow=lambda: JETZT)


class Antwort:
    def __init__(self, url, status, inhalt, kopf):
        self.url, self.status, self.headers, self.charset = url, status, kopf, "utf-8"
        self.content = self
        self._inhalt = inhalt.encode()

    async def iter_chunked(self, n):
        yield self._inhalt

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_):
        return None


class Internet:
    """Beantwortet Abrufe aus ``seiten`` (Anfang der Adresse → Text, Status oder Weiterleitung) und ``suche``."""

    def __init__(self):
        self.seiten, self.suche, self.abrufe = {}, {}, []

    def request(self, art, url, params=None, data=None, headers=None, timeout=None, allow_redirects=True):
        self.abrufe.append((url, params))
        assert not allow_redirects and "peBs-News" in headers["User-Agent"]
        if "bing.com" in url:
            return Antwort(url, 200, rss(self.suche.get(params["q"].split('"')[1], [])), {})
        if "overpass" in url:
            return Antwort(url, 200, self.orte, {})
        inhalt = self.seiten.get(url, 404)
        if isinstance(inhalt, int):
            return Antwort(url, inhalt, "", {})
        if inhalt.startswith("-> "):
            return Antwort(url, 302, "", {"Location": inhalt[3:]})
        return Antwort(url, 200, inhalt, {})


def rss(eintraege):
    return "<?xml version='1.0'?><rss xmlns:News='https://www.bing.com/news'><channel>" + "".join(
        f"<item><title>{t}</title><link>http://www.bing.com/news/apiclick.aspx?ref=x&amp;url={u.replace(':', '%3a').replace('/', '%2f')}&amp;c=1</link>"
        f"<description>{b}</description><pubDate>Thu, 24 Dec 2026 0{i % 9}:00:00 GMT</pubDate><News:Source>Testblatt via MSN</News:Source></item>"
        for i, (t, u, b) in enumerate(eintraege)) + "</channel></rss>"


@pytest.fixture
def hass():
    Store.ablage = {}
    h = SimpleNamespace(netz=Internet(), config=SimpleNamespace(latitude=48.762, longitude=8.167))

    async def async_add_executor_job(funktion, *a):
        return funktion(*a)

    h.async_add_executor_job = async_add_executor_job
    return h
