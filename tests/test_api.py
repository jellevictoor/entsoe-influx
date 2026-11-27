"""Regression tests for the evcc price feed.

evcc ranks quarter-hours by this price and applies its own tariff formula on top.
Rounding to whole cents made night quarters that differ by less than a cent
indistinguishable, and skewed the formula result by up to half a cent.
"""

from datetime import datetime, timedelta, timezone

import pytest

from entsoe_influx import api


class StubRecord:
    def __init__(self, time, price_mwh):
        self._time, self._price = time, price_mwh

    def get_time(self):
        return self._time

    def get_value(self):
        return self._price


class StubTable:
    def __init__(self, records):
        self.records = records


class StubClient:
    def __init__(self, records):
        self._records = records

    def query_api(self):
        client = self

        class QueryApi:
            def query(self, org, query):
                return [StubTable(client._records)]

        return QueryApi()

    def close(self):
        pass


@pytest.fixture
def influx_with(monkeypatch):
    def install(*prices_mwh):
        start = datetime(2026, 11, 25, 8, 45, tzinfo=timezone.utc)
        records = [
            StubRecord(start + timedelta(minutes=15 * i), p)
            for i, p in enumerate(prices_mwh)
        ]
        monkeypatch.setattr(api, "get_influx_client", lambda: StubClient(records))

    return install


def test_price_keeps_sub_cent_precision(influx_with):
    influx_with(270.29)

    [entry] = api.query_prices(tax=0.0)

    assert entry.value == pytest.approx(0.27029)


def test_tax_is_applied_without_rounding(influx_with):
    influx_with(270.29)

    [entry] = api.query_prices(tax=0.06)

    assert entry.value == pytest.approx(0.2865074)


def test_quarters_less_than_a_cent_apart_stay_distinct(influx_with):
    influx_with(208.6, 211.4)

    first, second = api.query_prices(tax=0.0)

    assert first.value < second.value
