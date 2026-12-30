"""Nelson-Siegel-Svensson: formulas, recovery of known parameters, par-yield fit."""

import numpy as np
import pytest

from qcore.curves import ParYieldQuote
from qcore.curves.nss import NSSParams, fit_par, fit_zero, nss_curve, nss_forward, nss_zero

TRUE = NSSParams(0.045, -0.006, -0.012, 0.018, 1.4, 9.0)
TIMES = np.array([0.25, 0.5, 1, 2, 3, 5, 7, 10, 15, 20, 25, 30])


def test_limits_and_long_end() -> None:
    assert nss_zero(TRUE, 1e-9) == pytest.approx(TRUE.beta0 + TRUE.beta1, abs=1e-9)
    assert nss_zero(TRUE, 5000.0) == pytest.approx(TRUE.beta0, abs=1e-4)


def test_forward_is_the_derivative_of_t_times_zero() -> None:
    t = np.linspace(0.1, 30, 50)
    h = 1e-6
    numeric = ((t + h) * nss_zero(TRUE, t + h) - (t - h) * nss_zero(TRUE, t - h)) / (2 * h)
    assert np.allclose(nss_forward(TRUE, t), numeric, atol=1e-9)


def test_fit_recovers_the_curve_it_was_given() -> None:
    fit = fit_zero(TIMES, nss_zero(TRUE, TIMES))
    assert fit.rmse_bp < 1e-4
    grid = np.linspace(0.25, 30, 120)
    assert np.max(np.abs(nss_zero(fit.params, grid) - nss_zero(TRUE, grid))) * 1e4 < 1e-4


def test_par_fit_reprices_par_yields_built_from_a_known_curve() -> None:
    curve = nss_curve(TRUE, __import__("datetime").date(2026, 1, 2))
    quotes = []
    for tenor in (0.25, 0.5, 1, 2, 3, 5, 7, 10, 20, 30):
        q = ParYieldQuote(tenor, 0.0)
        times = np.array(q.payment_times())
        dfs = curve.df(times)
        acc = np.diff(np.concatenate(([0.0], times)))
        quotes.append(ParYieldQuote(tenor, float((1 - dfs[-1]) / np.sum(acc * dfs))))
    fit = fit_par(quotes)
    assert fit.rmse_bp < 0.05  # the monthly sampling of the source curve is the only error
    assert len(fit.residuals_bp) == len(quotes)


def test_needs_six_points() -> None:
    with pytest.raises(ValueError):
        fit_zero([1, 2, 3], [0.01, 0.02, 0.03])
