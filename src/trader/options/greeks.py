"""Black-Scholes analytical Greeks estimator — strictly tagged as ESTIMATE when used."""

from __future__ import annotations

import math

from scipy.stats import norm

from trader.domain.enums import OptionType
from trader.domain.models import OptionGreeks


def estimate_greeks_bs(
    spot: float,
    strike: float,
    time_to_expiry_years: float,
    option_type: OptionType,
    risk_free_rate: float = 0.065,
    implied_vol: float = 0.15,
) -> OptionGreeks:
    """Estimate European option Greeks via Black-Scholes. Always sets is_estimated=True."""
    T = max(time_to_expiry_years, 1e-4)
    sigma = max(implied_vol, 0.01)
    if spot <= 0 or strike <= 0:
        return OptionGreeks(is_estimated=True, source="bs_estimate_invalid_input")

    sqrt_t = math.sqrt(T)
    d1 = (math.log(spot / strike) + (risk_free_rate + 0.5 * sigma * sigma) * T) / (sigma * sqrt_t)
    d2 = d1 - sigma * sqrt_t

    pdf_d1 = float(norm.pdf(d1))
    disc = math.exp(-risk_free_rate * T)

    if option_type == OptionType.CE:
        delta = float(norm.cdf(d1))
        theta = (
            -(spot * pdf_d1 * sigma) / (2.0 * sqrt_t)
            - risk_free_rate * strike * disc * float(norm.cdf(d2))
        ) / 365.0
        rho = (strike * T * disc * float(norm.cdf(d2))) / 100.0
    else:
        delta = float(norm.cdf(d1)) - 1.0
        theta = (
            -(spot * pdf_d1 * sigma) / (2.0 * sqrt_t)
            + risk_free_rate * strike * disc * float(norm.cdf(-d2))
        ) / 365.0
        rho = -(strike * T * disc * float(norm.cdf(-d2))) / 100.0

    gamma = pdf_d1 / (spot * sigma * sqrt_t)
    vega = (spot * pdf_d1 * sqrt_t) / 100.0

    return OptionGreeks(
        delta=round(delta, 4),
        gamma=round(gamma, 6),
        theta=round(theta, 4),
        vega=round(vega, 4),
        rho=round(rho, 4),
        iv=round(sigma, 4),
        is_estimated=True,
        source="black_scholes_estimate",
    )


def estimate_implied_vol(
    market_price: float,
    spot: float,
    strike: float,
    time_to_expiry_years: float,
    option_type: OptionType,
    risk_free_rate: float = 0.065,
) -> float | None:
    """Bisection solver for BS implied volatility; returns None if out of bounds."""
    if market_price <= 0 or spot <= 0 or strike <= 0 or time_to_expiry_years <= 0:
        return None
    T = max(time_to_expiry_years, 1e-4)
    disc = math.exp(-risk_free_rate * T)
    intrinsic = max(0.0, spot - strike * disc) if option_type == OptionType.CE else max(0.0, strike * disc - spot)
    if market_price < intrinsic:
        return None

    low, high = 0.01, 3.0
    for _ in range(40):
        mid = 0.5 * (low + high)
        sqrt_t = math.sqrt(T)
        d1 = (math.log(spot / strike) + (risk_free_rate + 0.5 * mid * mid) * T) / (mid * sqrt_t)
        d2 = d1 - mid * sqrt_t
        if option_type == OptionType.CE:
            price = spot * float(norm.cdf(d1)) - strike * disc * float(norm.cdf(d2))
        else:
            price = strike * disc * float(norm.cdf(-d2)) - spot * float(norm.cdf(-d1))
        if abs(price - market_price) < 0.05:
            return round(mid, 4)
        if price < market_price:
            low = mid
        else:
            high = mid
    return round(0.5 * (low + high), 4)
