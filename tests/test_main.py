import pandas as pd

from entsoe_influx.main import deduplicate_prices


def test_deduplicate_prices_keeps_single_series_unchanged():
    prices = pd.Series(
        [150.0, 160.0],
        index=pd.to_datetime(["2026-08-19T00:00Z", "2026-08-19T00:15Z"]),
    )

    result = deduplicate_prices(prices)

    pd.testing.assert_series_equal(result, prices)


def test_deduplicate_prices_prefers_nonzero_over_spurious_zero_duplicate():
    # ENTSO-E sometimes publishes two TimeSeries for the same quarter-hour:
    # the real auction result, and a spurious all-zero placeholder curve.
    ts = pd.Timestamp("2026-08-19T00:00Z")
    prices = pd.Series([192.0, 0.0], index=[ts, ts])

    result = deduplicate_prices(prices)

    assert len(result) == 1
    assert result.loc[ts] == 192.0


def test_deduplicate_prices_keeps_genuine_zero_when_no_alternative():
    ts = pd.Timestamp("2026-08-19T00:00Z")
    prices = pd.Series([0.0, 0.0], index=[ts, ts])

    result = deduplicate_prices(prices)

    assert len(result) == 1
    assert result.loc[ts] == 0.0


def test_deduplicate_prices_keeps_negative_price_over_spurious_zero():
    ts = pd.Timestamp("2026-08-19T00:00Z")
    prices = pd.Series([-5.2, 0.0], index=[ts, ts])

    result = deduplicate_prices(prices)

    assert len(result) == 1
    assert result.loc[ts] == -5.2
