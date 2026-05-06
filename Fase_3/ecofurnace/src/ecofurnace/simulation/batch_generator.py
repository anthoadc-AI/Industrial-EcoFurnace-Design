"""Schedule and orchestrate batches across the operational period.

This is the layer above the single-batch physics. It:

* iterates calendar days within a kiln's operational window,
* skips Sundays (Bolivian SME schedule),
* injects realistic downtime events (random unplanned + scheduled maintenance),
* assigns operators (3-shift rotation),
* aggregates each batch into a single ``batches`` row + emits sensor /
  emissions / energy / maintenance records via downstream modules.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta

import numpy as np
import pandas as pd

from ecofurnace.config import KilnConfig
from ecofurnace.simulation.emissions import sample_emissions_stream
from ecofurnace.simulation.kiln_physics import KilnBatchSimulator
from ecofurnace.simulation.sensor_streams import sample_sensor_stream

# --- Constants ----------------------------------------------------
_OPERATORS: list[str] = ["OP-101", "OP-102", "OP-103", "OP-104", "OP-105"]
_SHIFT_START_HOURS: tuple[int, ...] = (6, 14)  # two batches/day max
_TURNAROUND_MIN: int = 45  # cool-down + recharge between batches


@dataclass(slots=True)
class BatchOutputs:
    """All bronze records produced by a single batch run."""

    batch_row: dict
    sensors: pd.DataFrame
    emissions: pd.DataFrame
    energy: pd.DataFrame
    maintenance: pd.DataFrame = field(
        default_factory=lambda: pd.DataFrame(
            columns=["event_id", "ts", "kiln_id", "event_type", "downtime_min", "technician"]
        )
    )


def _hourly_energy_aggregate(sensors: pd.DataFrame, kiln_id: str, batch_id: str) -> pd.DataFrame:
    """Roll up the 5-min sensor stream to hourly meter readings."""
    if sensors.empty:
        return pd.DataFrame()
    df = sensors.set_index("ts").sort_index()
    hourly = df["fuel_flow_kg_h"].resample("1h").mean().to_frame("fuel_kg_h_avg")
    hourly["fuel_kg"] = hourly["fuel_kg_h_avg"]  # 1-hour bucket
    # Synthetic electricity for instrumentation, fans, controls.
    base_kwh = 8.0 if kiln_id.endswith("ECO") else 4.5
    hourly["electricity_kwh"] = base_kwh + np.random.default_rng(hash(batch_id) % 2**32).normal(
        0, 0.5, size=len(hourly)
    )
    hourly["kiln_id"] = kiln_id
    hourly["batch_id"] = batch_id
    hourly = hourly.reset_index().rename(columns={"index": "ts", "ts": "ts"})
    return hourly[["ts", "kiln_id", "batch_id", "fuel_kg", "electricity_kwh"]]


class BatchScheduler:
    """Emit a sequence of :class:`BatchOutputs` for a kiln × period."""

    def __init__(self, config: KilnConfig, rng: np.random.Generator) -> None:
        self.cfg = config
        self.rng = rng
        self.sim = KilnBatchSimulator(config, rng)
        self._batch_counter: int = 0
        self._maintenance_counter: int = 0

    # ------------------------------------------------------------------
    def _next_batch_id(self, day: date) -> str:
        self._batch_counter += 1
        return f"{self.cfg.kiln_id}-{day.isoformat()}-{self._batch_counter:04d}"

    def _is_workday(self, day: date) -> bool:
        # Bolivian SMB: Monday–Saturday production
        return day.weekday() != 6

    def _maybe_maintenance_event(self, day: date) -> tuple[bool, dict | None]:
        """5% chance of unplanned downtime; full Saturday-afternoon planned maint every 30 days."""
        if self.rng.random() < 0.05:
            self._maintenance_counter += 1
            event = {
                "event_id": f"MNT-{self.cfg.kiln_id}-{self._maintenance_counter:05d}",
                "ts": datetime.combine(day, time(8, 0)),
                "kiln_id": self.cfg.kiln_id,
                "event_type": self.rng.choice(
                    ["thermocouple_fail", "burner_clog", "refractory_crack",
                     "feeder_jam", "scrubber_purge"]
                ),
                "downtime_min": float(self.rng.uniform(60, 240)),
                "technician": self.rng.choice(["TEC-A", "TEC-B", "TEC-C"]),
            }
            return True, event
        return False, None

    # ------------------------------------------------------------------
    def run(
        self,
        period_start: date,
        period_end: date,
    ) -> list[BatchOutputs]:
        """Iterate days in the period; produce the batch ledger."""
        outputs: list[BatchOutputs] = []
        cur = period_start
        while cur <= period_end:
            if not self._is_workday(cur):
                cur += timedelta(days=1)
                continue

            # Insert maintenance event (skip the day if heavy)
            had_event, mnt_evt = self._maybe_maintenance_event(cur)
            if had_event and mnt_evt is not None and mnt_evt["downtime_min"] > 180:
                # Burns the day → no production but record event
                df_mnt = pd.DataFrame([mnt_evt])
                outputs.append(
                    BatchOutputs(
                        batch_row={},
                        sensors=pd.DataFrame(),
                        emissions=pd.DataFrame(),
                        energy=pd.DataFrame(),
                        maintenance=df_mnt,
                    )
                )
                cur += timedelta(days=1)
                continue

            # Run the day's two batches
            mnt_emitted = False
            for shift_h in _SHIFT_START_HOURS:
                start_ts = datetime.combine(cur, time(shift_h, 0))
                batch_id = self._next_batch_id(cur)
                operator = self.rng.choice(_OPERATORS)
                traj = self.sim.simulate_batch(start_ts=start_ts, batch_id=batch_id)

                sensors = sample_sensor_stream(traj, self.cfg, self.rng)
                emissions = sample_emissions_stream(traj, self.cfg, self.rng)
                energy = _hourly_energy_aggregate(sensors, self.cfg.kiln_id, batch_id)

                fuel_kg = traj.fuel_consumed_kg(
                    self.cfg.fuel_LHV_MJ_per_kg,
                    self.cfg.burner_efficiency,
                    self.cfg.heat_recirc_fraction,
                )
                quality_grade = self._grade_batch(traj.burn_off_fraction)

                batch_row = {
                    "batch_id": batch_id,
                    "kiln_id": self.cfg.kiln_id,
                    "kiln_label": self.cfg.label,
                    "start_ts": traj.start_ts,
                    "end_ts": traj.end_ts,
                    "duration_h": round(traj.duration_s / 3600.0, 3),
                    "operator_id": operator,
                    "char_input_kg": round(traj.char_charge_kg, 2),
                    "ac_output_kg": round(traj.ac_output_kg, 2),
                    "burn_off_pct": round(traj.burn_off_fraction * 100.0, 2),
                    "fuel_consumed_kg": round(fuel_kg, 2),
                    "T_max_C": round(float(np.max(traj.T_K)) - 273.15, 1),
                    "quality_grade": quality_grade,
                }
                outputs.append(
                    BatchOutputs(
                        batch_row=batch_row,
                        sensors=sensors,
                        emissions=emissions,
                        energy=energy,
                        maintenance=(
                            pd.DataFrame([mnt_evt])
                            if had_event and mnt_evt and not mnt_emitted
                            else pd.DataFrame()
                        ),
                    )
                )
                if had_event and mnt_evt:
                    mnt_emitted = True
                # Block subsequent shift if first one ran long
                if traj.end_ts.hour >= _SHIFT_START_HOURS[1] - 1 and shift_h == _SHIFT_START_HOURS[0]:
                    break

            cur += timedelta(days=1)
        return outputs

    @staticmethod
    def _grade_batch(burn_off: float) -> str:
        """Tied to operator's ability to hit the burn-off window."""
        if 0.50 <= burn_off <= 0.60:
            return "A"
        if 0.45 <= burn_off <= 0.65:
            return "B"
        return "C"
