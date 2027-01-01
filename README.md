# Techem Danmark for Home Assistant

An unofficial Home Assistant custom integration for viewing daily heat-consumption units from Techem Denmark. It provides monthly, projected-month, billing-year, room-level, and optional price-estimate sensors.

Techem data is commonly delayed by **1–3 days**. The integration skips null and partial daily readings and writes available values to Home Assistant's external long-term statistics using the **actual measurement date**, not the date the data arrived. Historical cumulative totals are rebuilt from the configured statistics start date to avoid artificial jumps after restarts or corrected readings.

## Installation

### Home Assistant Marketplace / HACS

Install **Techem Danmark** from the Home Assistant Community Store (HACS) under Integrations. If it is not listed yet, add this repository as a custom repository:

```text
https://github.com/GulleHN/ha-techem-dk
```

Choose **Integration** as the repository category, install it, and restart Home Assistant. Then go to **Settings → Devices & services → Add integration** and search for **Techem Danmark**.

### Manual installation

Copy `custom_components/techem_dk` into the `custom_components` directory of your Home Assistant configuration and restart Home Assistant.

## Configuration

1. Enter your Techem email and password. Credentials are stored in the Home Assistant config entry and are only sent to Techem's API.
2. The integration attempts to discover your tenancy. If the endpoint is unavailable, enter the tenancy ID manually; if multiple tenancies are found, select one.
3. Choose the recurring start date of your heating billing year (defaults to 1 April) and the date from which long-term statistics should be collected.
4. Open the integration's **Configure** screen to change the statistics start date. You can also enable price sensors and enter the variable price per unit, fixed daily cost, and monthly aconto payment.

Price sensors are estimates based on the entered tariff values. They are not invoices and may differ from the final statement.

## Sensors and statistics

The integration creates monthly total and forecast sensors, a billing-year total, and one monthly sensor per room. When pricing is enabled, it also creates total and room-level variable-price sensors, a forecast monthly price including fixed daily costs, and an aconto balance for the billing year.

The **Estimated monthly heating cost** sensor exposes the currently configured `price_per_unit` and `fixed_daily_cost` as attributes, including when its value is unknown because there are no current-month readings. These attributes reflect the current tariff settings, not tariff history; if rates change, they cannot recalculate historical daily costs at the rates that applied then.

Long-term statistics use IDs `techem_dk:total` and `techem_dk:<room_slug>`. Danish characters are transliterated in room slugs (`æ` → `ae`, `ø` → `oe`, `å` → `aa`). The total statistic includes a date only when every known HCA room has a valid value for that date.

## Dashboard examples

### Home Assistant statistics graph

```yaml
type: statistics-graph
title: Techem heat consumption
days_to_show: 90
chart_type: bar
period: day
stat_types:
  - sum
entities:
  - techem_dk:total
```

### ApexCharts comparison with thermostat demand

Install the community `apexcharts-card` separately. Replace the example climate entity with one from your Home Assistant instance.

```yaml
type: custom:apexcharts-card
header:
  show: true
  title: Techem and thermostat comparison
graph_span: 30d
series:
  - entity: sensor.techem_total_this_month
    name: Techem daily usage
    type: column
    yaxis_id: usage
    group_by:
      duration: 1d
      func: diff
  - entity: climate.example_thermostat
    attribute: temperature
    name: Thermostat target
    type: line
    yaxis_id: temperature
yaxis:
  - id: usage
    decimals: 1
  - id: temperature
    opposite: true
    decimals: 1
```

The displayed entity ID may differ if Home Assistant generated a customized ID. Use the actual IDs shown under **Settings → Devices & services → Entities**.

## Disclaimer

This is an unofficial community integration. It is not affiliated with, endorsed by, or supported by Techem. Use it at your own risk and verify readings and price estimates against your official Techem account and statement.

## Dansk

Integrationens måledata kan være 1–3 dage forsinkede. Dage uden en endelig værdi springes over, og langtidsstatistik føres på den faktiske måledato. Prisberegninger er vejledende og ikke officielle opgørelser fra Techem.
