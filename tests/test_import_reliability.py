"""Regression tests for the scheduled day-ahead import.

2026-12-09/10: ENTSO-E answered 599 on the 13:00 and 16:00 runs, the importer
logged it and exited 0, and tomorrow's prices only arrived at 19:00. The query
spanned nine days although the job only needs yesterday to tomorrow.
"""

import pandas as pd
import pytest
import requests
from typer.testing import CliRunner

from entsoe_influx import main as importer
from entsoe_influx.main import app, fetch_day_ahead_prices, price_window

BRUSSELS = "Europe/Brussels"

CLI_ARGS = [
    "main",
    "--entsoe-api-key",
    "test-key",
    "--influx-url",
    "http://influx.invalid:8086",
    "--influx-token",
    "test-token",
    "--influx-org",
    "test-org",
]


def server_error(status):
    response = requests.Response()
    response.status_code = status
    return requests.HTTPError(f"{status} Server Error", response=response)


class FlakyClient:
    """Fails with the given errors in order, then returns the prices."""

    def __init__(self, errors, prices):
        self.errors = list(errors)
        self.prices = prices
        self.calls = []

    def query_day_ahead_prices(self, country_code, start, end):
        self.calls.append((start, end))
        if self.errors:
            raise self.errors.pop(0)
        return self.prices


@pytest.fixture
def prices():
    index = pd.date_range("2026-12-09", periods=288, freq="15min", tz=BRUSSELS)
    return pd.Series(range(288), index=index, dtype=float)


@pytest.fixture(autouse=True)
def no_sleep(monkeypatch):
    monkeypatch.setattr(importer.time, "sleep", lambda seconds: None)


def test_window_spans_yesterday_through_tomorrow_in_local_days():
    now = pd.Timestamp("2026-12-10T13:05", tz=BRUSSELS)

    start, end = price_window(now)

    assert start == pd.Timestamp("2026-12-09T00:00", tz=BRUSSELS)
    assert end == pd.Timestamp("2026-12-12T00:00", tz=BRUSSELS)


def test_window_uses_local_day_just_after_midnight():
    now = pd.Timestamp("2026-12-10T23:30Z")  # 00:30 on Dec 11 in Brussels

    start, end = price_window(now)

    assert start == pd.Timestamp("2026-12-10T00:00", tz=BRUSSELS)
    assert end == pd.Timestamp("2026-12-13T00:00", tz=BRUSSELS)


def test_retries_entsoe_server_errors(prices):
    client = FlakyClient([server_error(599), server_error(503)], prices)

    result = fetch_day_ahead_prices(
        client, "BE", *price_window(pd.Timestamp.now(tz="UTC"))
    )

    assert len(client.calls) == 3
    assert len(result) == 288


def test_gives_up_after_the_last_attempt(prices):
    client = FlakyClient([server_error(599)] * 10, prices)

    with pytest.raises(requests.HTTPError):
        fetch_day_ahead_prices(client, "BE", *price_window(pd.Timestamp.now(tz="UTC")))


def test_does_not_retry_client_errors(prices):
    client = FlakyClient([server_error(401)], prices)

    with pytest.raises(requests.HTTPError):
        fetch_day_ahead_prices(client, "BE", *price_window(pd.Timestamp.now(tz="UTC")))

    assert len(client.calls) == 1


@pytest.fixture
def stub_clients(monkeypatch):
    written = []

    class StubWriteApi:
        def write(self, **kwargs):
            written.append(kwargs["record"])

    class StubInflux:
        def __init__(self, url, token, org):
            pass

        def write_api(self, write_options=None):
            return StubWriteApi()

        def close(self):
            pass

    class StubEntsoe:
        query = None

        def __init__(self, api_key):
            pass

        def query_day_ahead_prices(self, *args, **kwargs):
            return type(self).query(*args, **kwargs)

    monkeypatch.setattr(importer, "InfluxDBClient", StubInflux)
    monkeypatch.setattr(importer, "EntsoePandasClient", StubEntsoe)
    return StubEntsoe, written


def test_run_exits_non_zero_when_entsoe_keeps_failing(stub_clients):
    entsoe, written = stub_clients

    def failing(*args, **kwargs):
        raise server_error(599)

    entsoe.query = staticmethod(failing)

    result = CliRunner().invoke(app, CLI_ARGS)

    assert result.exit_code != 0
    assert written == []


def test_run_exits_non_zero_when_entsoe_returns_nothing(stub_clients):
    entsoe, written = stub_clients
    entsoe.query = staticmethod(lambda *a, **kw: pd.Series(dtype=float))

    result = CliRunner().invoke(app, CLI_ARGS)

    assert result.exit_code != 0
    assert written == []


def test_run_writes_prices_and_exits_zero(stub_clients, prices):
    entsoe, written = stub_clients
    entsoe.query = staticmethod(lambda *a, **kw: prices)

    result = CliRunner().invoke(app, CLI_ARGS)

    assert result.exit_code == 0, result.output
    assert len(written[0]) == 288
