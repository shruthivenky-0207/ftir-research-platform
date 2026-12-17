"""[10] Pixel grid built from recorded coordinates, never from record order."""

import numpy as np
import pandas as pd
from components.charts import grid_from, heatmap_figure


def test_10_grid_uses_coordinates_not_order():
    meta = pd.DataFrame({"pixel_row": [0, 1, 2], "pixel_col": [2, 0, 1]})
    g = grid_from(meta, [10.0, 20.0, 30.0], rows=3, cols=3)
    assert g[0, 2] == 10 and g[1, 0] == 20 and g[2, 1] == 30
    assert np.isnan(g).sum() == 6  # missing pixels stay missing (not filled)
    shuffled = meta.iloc[[2, 0, 1]].reset_index(drop=True)
    g2 = grid_from(shuffled, [30.0, 10.0, 20.0], rows=3, cols=3)
    assert np.array_equal(g, g2, equal_nan=True)


def test_heatmap_row_zero_at_top():
    fig = heatmap_figure(np.arange(9.0).reshape(3, 3), "t", "v", highlight=(1, 1))
    assert fig.layout.yaxis.autorange == "reversed" and len(fig.layout.shapes) == 1
