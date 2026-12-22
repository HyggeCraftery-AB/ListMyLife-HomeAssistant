# ListMyLife for Home Assistant

Your [ListMyLife](https://listmylife.cloud.hyggecraftery.com) shopping lists and to-dos as to-do lists in Home Assistant.
Add, tick off, edit, sort and delete items from dashboards, automations and voice ("Add milk to my shopping list").
If you allow it, also your running costs from the planner as sensors.

## Install

Needs Home Assistant 2025.12 or newer.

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

## Running costs

The planner of the app shows what goes out every month (rent, cars, subscriptions, groceries) and what is left. Home Assistant sees none of it until you allow it: in the app open **Settings → Connect ChatGPT, Claude and more → Home Assistant** and switch on **Costs**. With the next update you get a device *Costs* with one sensor each for

- what is left over per month, the total and the income,
- home & fixed costs, cars, subscriptions and budgets,
- every car, with its rate, insurance, tax and so on as attributes.

The numbers are the ones of the app: yearly amounts count with their share per month, one-off costs do not count. Reading them costs no extra call, they come with the lists. Switch **Costs** off and the sensors are removed.

The action `listmylife.set_cost` adds a cost, or changes the one that has this name already. For example, keep the electricity bill up to date:

```yaml
automation:
  - alias: Electricity bill in the planner
    triggers:
      - trigger: time
        at: "06:00:00"
    conditions:
      - condition: template
        value_template: "{{ now().day == 1 }}"
    actions:
      - action: listmylife.set_cost
        data:
          name: Electricity
          kind: fixed
          amount: "{{ states('sensor.electricity_cost_last_month') | float }}"
          every: month
```

`kind` is `fixed`, `car`, `subscription`, `flat_rate`, `once` or `income`, `every` is `month`, `quarter`, `half_year` or `year`. A new entry counts per month if you leave `every` out; an existing entry keeps everything you leave out, also its period. Each action is one call.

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

The integration talks only to the ListMyLife API. It stores one key in Home Assistant. Diagnostics contain counts only, never names, items or amounts. Costs are sent only after you allowed it for this connection in the app.
Remove the connection in the app (Settings → Connect ChatGPT, Claude and more) or delete the integration in Home Assistant.

## Problems

[Open an issue](https://github.com/HyggeCraftery-AB/ListMyLife-HomeAssistant/issues) and attach the diagnostics of the integration.
