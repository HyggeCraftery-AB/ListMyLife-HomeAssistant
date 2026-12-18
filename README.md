# ListMyLife for Home Assistant

Your [ListMyLife](https://listmylife.cloud.hyggecraftery.com) shopping lists and to-dos as to-do lists in Home Assistant.
Add, tick off, edit, sort and delete items from dashboards, automations and voice ("Add milk to my shopping list").

## Install

1. In Home Assistant open HACS, or click:

   [![Open HACS repository](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=HyggeCraftery-AB&repository=ListMyLife-HomeAssistant&category=integration)

   If HACS does not know the repository yet: HACS → ⋮ → Custom repositories → `https://github.com/HyggeCraftery-AB/ListMyLife-HomeAssistant`, type *Integration*.
2. Download **ListMyLife** and restart Home Assistant.
3. Add the integration:

   [![Add integration](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=listmylife)

4. In the ListMyLife app open **Settings → Connect ChatGPT, Claude and more → New connection → Home Assistant** and type the 6-digit code into Home Assistant. Done.

No account, no password and no API key to copy.

## What you get

- One to-do entity per list (shopping lists, shops list, to-do list), named like in the app.
- Items in the order of the app. The state of each entity is the number of open items.
- Notes as description. On the to-do list: due date and time. Ticking off a repeating to-do moves it to its next date, like the app.
- New lists appear by themselves.
- Ready for Assist: each list is its own device named like the list in the app (for example *Groceries*), so "Add milk to Groceries" works. A list renamed in the app is renamed here; a list deleted in the app (or no longer shared) is removed.

## Free and Pro

ListMyLife Pro is a one-time purchase in the app: no subscription, no renewal. Every call to ListMyLife counts:

| | Updates |
|---|---|
| Pro (one-time purchase in the app, no subscription) | every minute, no limits |
| Free, first 30 days after connecting | every minute |
| Free after that | twice a day (25 calls a week for reading and changes) |

A change made in Home Assistant shows at once. When the free calls of a week are used up, Home Assistant keeps the last state, shows a notice under *Settings → Repairs* and continues on Monday.
On Free, Home Assistant uses the one connection (like an AI assistant).

## Privacy

The integration talks only to the ListMyLife API. It stores one key in Home Assistant. Diagnostics contain counts only, never names or items.
Remove the connection in the app (Settings → Connect ChatGPT, Claude and more) or delete the integration in Home Assistant.

## Problems

[Open an issue](https://github.com/HyggeCraftery-AB/ListMyLife-HomeAssistant/issues) and attach the diagnostics of the integration.
