"""Recipe Manager integration for Home Assistant."""
from __future__ import annotations

import logging

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers.typing import ConfigType

from .const import (
    DOMAIN,
    EVENT_RECIPE_ADDED,
    EVENT_RECIPE_UPDATED,
    EVENT_RECIPE_DELETED,
    EVENT_MEAL_PLAN_UPDATED,
    EVENT_GLOBAL_TIMER_ADDED,
    EVENT_GLOBAL_TIMER_UPDATED,
    EVENT_GLOBAL_TIMER_DELETED,
)
from .storage import RecipeStorage, GlobalTimerStorage

_LOGGER = logging.getLogger(__name__)

PLATFORMS = [Platform.SENSOR]

DATA_STORAGE = f"{DOMAIN}_storage"
DATA_GLOBAL_TIMER_STORAGE = f"{DOMAIN}_global_timer_storage"


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    return True


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up Recipe Manager from a config entry."""
    _LOGGER.info("Setting up Recipe Manager")

    storage = RecipeStorage(hass)
    await storage.async_load()

    timer_storage = GlobalTimerStorage(hass)
    await timer_storage.async_load()

    # Read installed version from manifest
    import json as _json
    import os as _os
    _component_path = _os.path.dirname(__file__)
    with open(_os.path.join(_component_path, "manifest.json")) as _f:
        _manifest = _json.load(_f)

    hass.data.setdefault(DOMAIN, {})
    hass.data[DOMAIN][DATA_STORAGE] = storage
    hass.data[DOMAIN][DATA_GLOBAL_TIMER_STORAGE] = timer_storage
    hass.data[DOMAIN]["version"] = _manifest.get("version", "unknown")

    entry.async_on_unload(entry.add_update_listener(_update_listener))

    await _register_websocket_handlers(hass)
    await _register_frontend(hass)

    # Dummy listeners so non-admin users can subscribe to events
    def _noop(event):
        pass

    for evt in [
        EVENT_RECIPE_ADDED, EVENT_RECIPE_UPDATED, EVENT_RECIPE_DELETED, EVENT_MEAL_PLAN_UPDATED,
        EVENT_GLOBAL_TIMER_ADDED, EVENT_GLOBAL_TIMER_UPDATED, EVENT_GLOBAL_TIMER_DELETED,
    ]:
        hass.bus.async_listen(evt, _noop)

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)

    _LOGGER.info("Recipe Manager setup complete")
    return True


async def _update_listener(hass: HomeAssistant, entry: ConfigEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    _LOGGER.info("Unloading Recipe Manager")
    unload_ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unload_ok and DOMAIN in hass.data:
        hass.data[DOMAIN].pop(DATA_STORAGE, None)
    return unload_ok


async def _register_websocket_handlers(hass: HomeAssistant) -> None:
    from homeassistant.components import websocket_api
    from .websocket import handlers as h

    cmds = [
        h.websocket_subscribe,
        # Recipes
        h.websocket_get_all_recipes,
        h.websocket_get_recipe,
        h.websocket_scrape_recipe,
        h.websocket_add_recipe,
        h.websocket_update_recipe,
        h.websocket_delete_recipe,
        h.websocket_toggle_favourite,
        h.websocket_download_recipe_image,
        # Tags
        h.websocket_get_tags,
        # Meal Plan
        h.websocket_get_meal_plan,
        h.websocket_add_meal_plan,
        h.websocket_remove_meal_plan,
        h.websocket_clear_meal_plan,
        # Import
        h.websocket_import_recipe_keeper,
        h.websocket_upload_recipe_image,
        # Global Timers
        h.websocket_get_global_timers,
        h.websocket_add_global_timer,
        h.websocket_update_global_timer,
        h.websocket_delete_global_timer,
        h.websocket_get_info,
        h.websocket_backup,
    ]
    for cmd in cmds:
        websocket_api.async_register_command(hass, cmd)


def _file_hash(path) -> str:
    """Short content hash of a file, for cache-busting its URL (blocking I/O)."""
    import hashlib

    try:
        return hashlib.sha256(path.read_bytes()).hexdigest()[:10]
    except OSError:
        return "0"


async def _register_frontend(hass: HomeAssistant) -> None:
    """Serve the bundled card JS and register it as a Lovelace resource.

    This covers direct (non-HACS) installs and local development.
    When the card is also installed via HACS the duplicate registration is
    harmless — browsers deduplicate ES module loads by URL.
    """
    import pathlib
    from homeassistant.components.frontend import add_extra_js_url

    www_dir = pathlib.Path(__file__).parent / "www"
    url_base = f"/{DOMAIN}/static"

    from homeassistant.components.http import StaticPathConfig
    await hass.http.async_register_static_paths([
        StaticPathConfig(url_base, str(www_dir), cache_headers=False)
    ])

    # Version the URL with a hash of the card file. The file is served from the
    # same path every release without cache headers, so browsers and the
    # Companion app could otherwise keep running an old card after an update.
    card_file = www_dir / "recipe-manager-card.js"
    card_hash = await hass.async_add_executor_job(_file_hash, card_file)
    card_url = f"{url_base}/recipe-manager-card.js?v={card_hash}"
    add_extra_js_url(hass, card_url)
    _LOGGER.debug("Registered frontend resource: %s", card_url)
