"""Download and resolve current Angel One instrument-master records."""

from __future__ import annotations

import json
from datetime import date, datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import pandas as pd
import requests

from config.settings import settings
from src.utils.logger import get_logger

logger = get_logger(__name__)
MASTER_COLUMNS = ("token", "symbol", "name", "exch_seg", "instrumenttype")


class InstrumentMasterError(RuntimeError):
    pass


class InstrumentMaster:
    def __init__(self, cache_path: Path | None = None) -> None:
        self.cache_path = cache_path or settings.raw_dir / "instrument_master.json"

    def download(self) -> pd.DataFrame:
        response = requests.get(settings.instrument_master_url, timeout=30)
        response.raise_for_status()
        try:
            payload: Any = response.json()
        except json.JSONDecodeError as exc:
            raise InstrumentMasterError("Instrument master response was not valid JSON.") from exc
        if not isinstance(payload, list) or not payload:
            raise InstrumentMasterError("Instrument master response was empty or malformed.")
        self.cache_path.parent.mkdir(parents=True, exist_ok=True)
        self.cache_path.write_text(json.dumps(payload), encoding="utf-8")
        return self._frame(payload)

    def load(self, refresh: bool = False) -> pd.DataFrame:
        if refresh or not self.cache_path.exists():
            return self.download()
        try:
            payload = json.loads(self.cache_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise InstrumentMasterError(f"Could not read instrument master: {exc}") from exc
        return self._frame(payload)

    @staticmethod
    def _frame(payload: Any) -> pd.DataFrame:
        if not isinstance(payload, list):
            raise InstrumentMasterError("Instrument master must be a JSON list.")
        frame = pd.DataFrame(payload)
        missing = set(MASTER_COLUMNS).difference(frame.columns)
        if missing:
            raise InstrumentMasterError(
                f"Instrument master lacks columns: {', '.join(sorted(missing))}"
            )
        frame["token"] = frame["token"].astype(str)
        return frame

    def resolve_nifty_index(self, refresh: bool = False) -> dict[str, str]:
        frame = self.load(refresh=refresh)
        exchange = settings.exchange.upper()
        name = settings.index_name.upper()
        candidates = frame[
            frame["exch_seg"].astype(str).str.upper().eq(exchange)
            & frame["name"].astype(str).str.upper().eq(name)
            & frame["instrumenttype"].astype(str).str.upper().isin({"AMXIDX", "INDEX"})
        ]
        if candidates.empty:
            raise InstrumentMasterError(
                "Could not resolve the NIFTY index in the current instrument master "
                f"(exchange={exchange}, name={name}, type=AMXIDX/INDEX)."
            )
        if len(candidates) != 1:
            symbols = candidates["symbol"].astype(str).tolist()
            raise InstrumentMasterError(
                f"Instrument lookup is ambiguous for the NIFTY index: {symbols}"
            )
        row = candidates.iloc[0]
        token = str(row["token"]).strip()
        if not token.isdigit():
            raise InstrumentMasterError(f"Resolved instrument token is invalid: {token!r}")
        logger.info(
            "Resolved current NIFTY index token from master (exchange=%s, symbol=%s).",
            exchange,
            row["symbol"],
        )
        return {
            "token": token,
            "symbol": str(row["symbol"]),
            "exchange": exchange,
            "instrument_type": str(row["instrumenttype"]),
        }

    def resolve_nifty_future(
        self,
        expiry: date | None = None,
        refresh: bool = False,
    ) -> dict[str, str]:
        frame = self.load(refresh=refresh)
        candidates = frame[
            frame["exch_seg"].astype(str).str.upper().eq("NFO")
            & frame["name"].astype(str).str.upper().eq("NIFTY")
            & frame["instrumenttype"].astype(str).str.upper().eq("FUTIDX")
        ].copy()
        if candidates.empty or "expiry" not in candidates:
            raise InstrumentMasterError("No NIFTY FUTIDX contracts were found in the instrument master.")
        candidates["_expiry"] = pd.to_datetime(
            candidates["expiry"], format="%d%b%Y", errors="coerce"
        ).dt.date
        if candidates["_expiry"].isna().any():
            raise InstrumentMasterError("NIFTY futures master has an invalid expiry.")
        if expiry is not None:
            candidates = candidates[candidates["_expiry"].eq(expiry)]
        else:
            today = datetime.now(ZoneInfo("Asia/Kolkata")).date()
            candidates = candidates[candidates["_expiry"].ge(today)]
            if not candidates.empty:
                nearest = candidates["_expiry"].min()
                candidates = candidates[candidates["_expiry"].eq(nearest)]
        if len(candidates) != 1:
            raise InstrumentMasterError(
                "Could not uniquely resolve the requested NIFTY futures expiry "
                "from the current instrument master."
            )
        row = candidates.iloc[0]
        token = str(row["token"]).strip()
        if not token.isdigit():
            raise InstrumentMasterError("Resolved NIFTY futures token is invalid.")
        return {
            "token": token,
            "symbol": str(row["symbol"]),
            "exchange": "NFO",
            "instrument_type": "FUTIDX",
            "expiry": row["_expiry"].isoformat(),
        }

    def resolve_nifty_options(
        self,
        expiry: date | None = None,
        refresh: bool = False,
    ) -> list[dict[str, str | float]]:
        frame = self.load(refresh=refresh)
        candidates = frame[
            frame["exch_seg"].astype(str).str.upper().eq("NFO")
            & frame["name"].astype(str).str.upper().eq("NIFTY")
            & frame["instrumenttype"].astype(str).str.upper().eq("OPTIDX")
        ].copy()
        required = {"expiry", "strike", "symbol"}
        missing = required.difference(candidates.columns)
        if candidates.empty or missing:
            raise InstrumentMasterError(
                "NIFTY options master is empty or lacks expiry/strike/symbol fields."
            )
        candidates["_expiry"] = pd.to_datetime(
            candidates["expiry"], format="%d%b%Y", errors="coerce"
        ).dt.date
        if candidates["_expiry"].isna().any():
            raise InstrumentMasterError("NIFTY options master has an invalid expiry.")
        if expiry is not None:
            candidates = candidates[candidates["_expiry"].eq(expiry)]
        else:
            today = datetime.now(ZoneInfo("Asia/Kolkata")).date()
            candidates = candidates[candidates["_expiry"].ge(today)]
            if not candidates.empty:
                nearest = candidates["_expiry"].min()
                candidates = candidates[candidates["_expiry"].eq(nearest)]
        if candidates.empty:
            raise InstrumentMasterError("No NIFTY option contracts match the requested expiry.")

        contracts: list[dict[str, str | float]] = []
        for _, row in candidates.iterrows():
            token = str(row["token"]).strip()
            symbol = str(row["symbol"]).strip().upper()
            option_type = symbol[-2:]
            expiry_prefix = f"NIFTY{row['_expiry'].strftime('%d%b%y').upper()}"
            strike_text = symbol[len(expiry_prefix) : -2] if symbol.startswith(expiry_prefix) else ""
            if (
                not token.isdigit()
                or option_type not in {"CE", "PE"}
                or not strike_text.isdigit()
            ):
                raise InstrumentMasterError("NIFTY option contract has an invalid token or symbol.")
            try:
                strike = float(row["strike"]) / 100.0
                symbol_strike = float(strike_text)
            except (TypeError, ValueError):
                raise InstrumentMasterError("NIFTY option contract has an invalid strike.") from None
            if abs(symbol_strike - strike) > 0.01:
                raise InstrumentMasterError(
                    "NIFTY option strike does not match the instrument-master symbol."
                )
            contracts.append(
                {
                    "token": token,
                    "symbol": symbol,
                    "exchange": "NFO",
                    "instrument_type": "OPTIDX",
                    "expiry": row["_expiry"].isoformat(),
                    "strike": strike,
                    "option_type": option_type,
                }
            )
        if len({contract["token"] for contract in contracts}) != len(contracts):
            raise InstrumentMasterError("NIFTY options master contains duplicate tokens.")
        option_pairs = {
            (float(contract["strike"]), str(contract["option_type"]))
            for contract in contracts
        }
        strikes = {strike for strike, _ in option_pairs}
        expected_pairs = {
            (strike, option_type)
            for strike in strikes
            for option_type in ("CE", "PE")
        }
        if len(option_pairs) != len(contracts) or option_pairs != expected_pairs:
            raise InstrumentMasterError(
                "NIFTY options master has duplicate strike/type records or lacks a CE "
                "or PE contract for one or more strikes."
            )
        return sorted(
            contracts,
            key=lambda contract: (float(contract["strike"]), str(contract["option_type"])),
        )
