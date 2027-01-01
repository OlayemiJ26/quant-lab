"""Credit: hazard-rate curves and CDS under the ISDA standard model."""

from qcore.credit.cds import (
    Cds,
    CdsQuote,
    CdsRisk,
    CdsValue,
    Coupon,
    bootstrap_hazard,
    cds_maturity,
    cds_risk,
    cds_schedule,
    flat_hazard_from_spread,
    next_twentieth,
    previous_twentieth,
    upfront_from_spread,
    value_cds,
)
from qcore.credit.hazard import HazardCurve, InvalidHazardCurveError

__all__ = [
    "Cds",
    "CdsQuote",
    "CdsRisk",
    "CdsValue",
    "Coupon",
    "HazardCurve",
    "InvalidHazardCurveError",
    "bootstrap_hazard",
    "cds_maturity",
    "cds_risk",
    "cds_schedule",
    "flat_hazard_from_spread",
    "next_twentieth",
    "previous_twentieth",
    "upfront_from_spread",
    "value_cds",
]
