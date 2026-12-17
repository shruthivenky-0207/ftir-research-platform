"""[9] Spectral comparison charts: FTIR axis orientation, values plotted unchanged."""

import numpy as np
from components.charts import spectrum_figure

AX = np.linspace(3996.36, 1199.86, 882)


def test_09_overlay_multiple_spectra_preserves_values():
    a, b = np.random.default_rng(1).random(882), np.random.default_rng(2).random(882)
    fig = spectrum_figure(AX, [("px1", a), ("px2", b)], "Absorbance (AU)")
    assert len(fig.data) == 2
    assert np.array_equal(np.asarray(fig.data[0].y), a) and np.array_equal(
        np.asarray(fig.data[1].y), b
    )
    assert fig.layout.xaxis.autorange == "reversed"  # FTIR convention: high wavenumber on the left
    assert (
        "cm⁻¹" in fig.layout.xaxis.title.text and fig.layout.yaxis.title.text == "Absorbance (AU)"
    )


def test_unknown_measurement_label_propagates():
    fig = spectrum_figure(AX, [("s", np.ones(882))], "Intensity (measurement type unknown)")
    assert "unknown" in fig.layout.yaxis.title.text
