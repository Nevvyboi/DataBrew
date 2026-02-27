#Forecasting engine for dashboard trend projections.
#
#Uses Holt-Winters exponential smoothing (additive) with numpy.
#Falls back to Holt linear trend when insufficient data for seasonal
#decomposition. No statsmodels dependency.

import numpy as np


def _detect_season_length(values):
    """Detect dominant seasonal period via autocorrelation.
    Returns season length (int) or None.
    """
    n = len(values)
    if n < 6:
        return None

    arr = np.array(values, dtype=np.float64)
    arr = arr - arr.mean()
    norm = np.sum(arr ** 2)
    if norm == 0:
        return None

    max_lag = min(n // 2, 26)
    if max_lag < 2:
        return None

    best_lag = None
    best_corr = 0.3  # minimum threshold

    for lag in range(2, max_lag + 1):
        corr = np.sum(arr[:n - lag] * arr[lag:]) / norm
        if corr > best_corr:
            best_corr = corr
            best_lag = lag

    if best_lag and n >= best_lag * 2:
        return best_lag
    return None


def _holt_linear(values, alpha=0.3, beta=0.1):
    """Holt's linear trend method (double exponential smoothing).
    Returns (level, trend, fitted, residuals).
    """
    n = len(values)
    level = values[0]
    trend = float(np.mean(np.diff(values[:min(n, 5)]))) if n >= 2 else 0.0

    fitted = np.zeros(n)
    fitted[0] = level + trend

    for i in range(1, n):
        prev_level = level
        level = alpha * values[i] + (1 - alpha) * (prev_level + trend)
        trend = beta * (level - prev_level) + (1 - beta) * trend
        fitted[i] = level + trend

    residuals = values - fitted
    return level, trend, fitted, residuals


def _holt_winters_additive(values, season_length, alpha=0.3, beta=0.1, gamma=0.3):
    """Holt-Winters additive method (triple exponential smoothing).
    Returns (level, trend, seasonal, fitted, residuals).
    """
    n = len(values)
    m = season_length

    first_cycle = values[:m]
    cycle_mean = np.mean(first_cycle)
    seasonal = first_cycle - cycle_mean

    if n >= 2 * m:
        first_mean = np.mean(values[:m])
        second_mean = np.mean(values[m:2 * m])
        level = first_mean
        trend = (second_mean - first_mean) / m
    else:
        level = cycle_mean
        trend = 0.0

    fitted = np.zeros(n)

    for i in range(n):
        s_idx = i % m
        fitted[i] = level + trend + seasonal[s_idx]

        prev_level = level
        level = alpha * (values[i] - seasonal[s_idx]) + (1 - alpha) * (prev_level + trend)
        trend = beta * (level - prev_level) + (1 - beta) * trend
        seasonal[s_idx] = gamma * (values[i] - level) + (1 - gamma) * seasonal[s_idx]

    residuals = values - fitted
    return level, trend, seasonal.copy(), fitted, residuals


def _optimize_params(values):
    """Grid search for best Holt linear smoothing parameters."""
    best_rmse = np.inf
    best_params = (0.3, 0.1)

    for a in (0.1, 0.2, 0.3, 0.5, 0.7):
        for b in (0.01, 0.05, 0.1, 0.2):
            _, _, _, residuals = _holt_linear(values, alpha=a, beta=b)
            rmse = np.sqrt(np.mean(residuals ** 2))
            if rmse < best_rmse:
                best_rmse = rmse
                best_params = (a, b)

    return best_params


def forecast_trend(historical_values, periods_ahead=3):
    """Generate forecast with confidence intervals.

    Uses Holt-Winters (additive) if enough data for seasonal detection,
    otherwise falls back to Holt linear trend method.

    Args:
        historical_values: list of numeric values (one per period).
        periods_ahead: how many future periods to forecast.

    Returns: list of {value, lower, upper} for each future period, or [].
    """
    if not historical_values or len(historical_values) < 2:
        return []

    values = np.array(historical_values, dtype=np.float64)
    n = len(values)

    season_length = _detect_season_length(values)

    if season_length and n >= season_length * 2:
        # Holt-Winters additive (trend + seasonality)
        level, trend, seasonal, fitted, residuals = _holt_winters_additive(
            values, season_length,
        )
        se = float(np.sqrt(np.mean(residuals ** 2)))

        forecasts = []
        for j in range(1, periods_ahead + 1):
            s_idx = (n + j - 1) % season_length
            predicted = level + trend * j + seasonal[s_idx]
            margin = se * 1.96 * np.sqrt(1 + j * 0.15)
            forecasts.append({
                'value': max(0, round(float(predicted), 2)),
                'lower': max(0, round(float(predicted - margin), 2)),
                'upper': round(float(predicted + margin), 2),
            })
        return forecasts

    else:
        # Holt linear (trend only, no seasonality)
        alpha, beta = _optimize_params(values)
        level, trend, fitted, residuals = _holt_linear(values, alpha=alpha, beta=beta)
        se = float(np.sqrt(np.mean(residuals ** 2)))

        forecasts = []
        for j in range(1, periods_ahead + 1):
            predicted = level + trend * j
            margin = se * 1.96 * np.sqrt(1 + j * 0.2)
            forecasts.append({
                'value': max(0, round(float(predicted), 2)),
                'lower': max(0, round(float(predicted - margin), 2)),
                'upper': round(float(predicted + margin), 2),
            })
        return forecasts
