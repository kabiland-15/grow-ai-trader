"""Dynamic NIFTY Options Contract Selection Engine (zero hardcoded strikes/lots/expiries)."""

from __future__ import annotations

from datetime import date, datetime

from trader.config import OptionsSelectionConfig
from trader.domain.enums import OptionType
from trader.domain.models import Instrument, OptionSnapshot, SelectedOption
from trader.options.greeks import estimate_greeks_bs, estimate_implied_vol


class OptionsSelector:
    """Selects liquid, valid long CE or PE contracts strictly from point-in-time snapshots."""

    def __init__(self, config: OptionsSelectionConfig) -> None:
        self.config = config

    def select_contract(
        self,
        snapshots: list[OptionSnapshot],
        instruments: dict[str, Instrument],
        spot_price: float,
        option_type: OptionType,
        decision_time: datetime,
        is_replay: bool = True,
        moneyness_rule: str | None = None,
        preferred_expiry: date | None = None,
    ) -> tuple[SelectedOption | None, list[str]]:
        """Return (selected_option, rejection_reasons)."""
        rejections: list[str] = []
        rule = (moneyness_rule or self.config.moneyness_rule).upper()

        # Filter by option type, timestamp <= decision_time (no look-ahead), non-expired
        candidates = [
            s
            for s in snapshots
            if s.option_type == option_type
            and s.timestamp <= decision_time
            and s.expiry_date >= decision_time.date()
            and s.ltp > 0
        ]
        if not candidates:
            return None, ["No valid non-expired option snapshots available at decision time."]

        # Expiry selection (never hardcoded)
        expiries = sorted({c.expiry_date for c in candidates})
        if preferred_expiry and preferred_expiry in expiries:
            target_expiry = preferred_expiry
        elif self.config.prefer_nearest_expiry:
            target_expiry = expiries[0]
            # Avoid late expiry-day theta/gamma pin if next expiry exists
            hh_mm = decision_time.strftime("%H:%M")
            if (
                target_expiry == decision_time.date()
                and hh_mm >= self.config.avoid_expiry_day_after
                and len(expiries) > 1
            ):
                target_expiry = expiries[1]
        else:
            target_expiry = expiries[-1]

        exp_candidates = [c for c in candidates if c.expiry_date == target_expiry]
        strikes = sorted({c.strike_price for c in exp_candidates})
        if not strikes:
            return None, [f"No strikes available for expiry {target_expiry}."]

        atm_strike = min(strikes, key=lambda st: abs(st - spot_price))
        atm_idx = strikes.index(atm_strike)

        # Determine target strike index based on moneyness rule
        if rule == "ATM":
            target_idx = atm_idx
        elif rule == "ITM_1":
            target_idx = atm_idx - 1 if option_type == OptionType.CE else atm_idx + 1
        elif rule == "OTM_1":
            target_idx = atm_idx + 1 if option_type == OptionType.CE else atm_idx - 1
        elif rule == "OTM_2":
            target_idx = atm_idx + 2 if option_type == OptionType.CE else atm_idx - 2
        else:
            target_idx = atm_idx

        target_idx = max(0, min(len(strikes) - 1, target_idx))
        target_strike = strikes[target_idx]

        # Score nearby strikes preferring target moneyness
        ranked: list[SelectedOption] = []
        for snap in exp_candidates:
            checks: list[str] = []
            warnings: list[str] = []

            if snap.ltp < self.config.min_premium or snap.ltp > self.config.max_premium:
                rejections.append(f"{snap.trading_symbol}: premium {snap.ltp:.2f} outside range.")
                continue
            checks.append("premium_range")

            if snap.volume < self.config.min_volume:
                rejections.append(f"{snap.trading_symbol}: volume {snap.volume} < {self.config.min_volume}.")
                continue
            checks.append("volume_liquidity")

            if snap.open_interest is not None and snap.open_interest < self.config.min_open_interest:
                rejections.append(
                    f"{snap.trading_symbol}: OI {snap.open_interest} < {self.config.min_open_interest}."
                )
                continue
            if snap.open_interest is not None:
                checks.append("oi_liquidity")
            else:
                warnings.append("Open Interest missing")

            spread = snap.spread_pct
            if spread is not None:
                if spread > self.config.max_bid_ask_spread_pct:
                    rejections.append(
                        f"{snap.trading_symbol}: spread {spread:.2f}% > {self.config.max_bid_ask_spread_pct}%."
                    )
                    continue
                checks.append("bid_ask_spread")
            else:
                warnings.append("Bid/ask spread unavailable")

            # Greeks check (never silently invent broker Greeks)
            greeks = snap.greeks
            if greeks is None or greeks.delta is None:
                if is_replay and self.config.allow_estimated_greeks_in_replay:
                    dte_days = max(0.25, (snap.expiry_date - decision_time.date()).days + 0.5)
                    t_years = dte_days / 365.0
                    iv_est = estimate_implied_vol(
                        snap.ltp, spot_price, snap.strike_price, t_years, option_type
                    ) or 0.15
                    greeks = estimate_greeks_bs(
                        spot_price, snap.strike_price, t_years, option_type, implied_vol=iv_est
                    )
                    snap = snap.model_copy(update={"greeks": greeks})
                    warnings.append("Greeks estimated via Black-Scholes (is_estimated=True)")
                elif not is_replay and self.config.require_greeks_in_live:
                    rejections.append(f"{snap.trading_symbol}: missing live Greeks.")
                    continue
            else:
                abs_delta = abs(greeks.delta)
                if abs_delta < self.config.min_abs_delta or abs_delta > self.config.max_abs_delta:
                    rejections.append(
                        f"{snap.trading_symbol}: |delta| {abs_delta:.2f} outside bounds."
                    )
                    continue
                checks.append("delta_range")

            inst = instruments.get(snap.groww_symbol)
            if inst is None:
                rejections.append(f"{snap.trading_symbol}: missing from instrument master.")
                continue

            strike_dist = abs(snap.strike_price - target_strike)
            liq_score = min(1.0, (snap.volume / max(self.config.min_volume * 10, 1)))
            spread_penalty = (spread or 0.5) * 0.1
            score = 100.0 - strike_dist * 0.2 + liq_score * 10.0 - spread_penalty

            label = "ATM" if snap.strike_price == atm_strike else (
                "ITM"
                if (option_type == OptionType.CE and snap.strike_price < spot_price)
                or (option_type == OptionType.PE and snap.strike_price > spot_price)
                else "OTM"
            )
            ranked.append(
                SelectedOption(
                    snapshot=snap,
                    instrument=inst,
                    moneyness_label=label,
                    score=round(score, 3),
                    selection_reason=(
                        f"Selected {label} {option_type.value} {snap.trading_symbol} "
                        f"(expiry {snap.expiry_date}, lot {inst.lot_size}, LTP {snap.ltp:.2f}, score {score:.1f})."
                    ),
                    checks_passed=checks,
                    warnings=warnings,
                )
            )

        if not ranked:
            return None, rejections or ["No contracts passed liquidity and data-quality checks."]

        ranked.sort(key=lambda item: item.score, reverse=True)
        return ranked[0], rejections
