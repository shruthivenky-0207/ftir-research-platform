"""Phase 3 serverless compatibility + real-sample parse test (one-time run).

Reads 1 real OPUS tile + its derived HDF5 cube from the Bronze UC volume (read-only), validates,
and writes ~1,024 validated rows to the Silver STAGING volume as Delta. No other writes.
"""

import hashlib
import json
import platform
import sys
import time

# serverless spark_python_task does not define __file__; code dir is fixed
sys.path.insert(0, "/Workspace/Users/shruthivenkataraman07@gmail.com/ftir/phase3")

import h5py  # noqa: E402
import numpy as np  # noqa: E402
from opus import PARSER_VERSION, parse_opus  # noqa: E402
from pyspark.sql import SparkSession  # noqa: E402
from pyspark.sql import types as T  # noqa: E402

BRONZE = "/Volumes/workspace/ftir_bronze/raw_samples"
REG = "261008_RN0706-5_Rep1/RN0706-5_Rep1_reg11"
TILE = f"{BRONZE}/{REG}/FPA_trans/RN0706-5_Rep1_reg11_0.0"
CUBE = f"{BRONZE}/{REG}/RN0706-5_Rep1_reg11_FPA_trans.hdf5"
OUT = "/Volumes/workspace/ftir_silver/staging/parse_test"
RESULT = "/Volumes/workspace/ftir_silver/staging/parse_test_result.json"

t0 = time.time()
res = {
    "env": {
        "python": platform.python_version(),
        "numpy": np.__version__,
        "h5py": h5py.__version__,
        "hdf5": h5py.version.hdf5_version,
        "parser": PARSER_VERSION,
    },
    "checks": {},
}


def check(name, ok, detail=""):
    res["checks"][name] = {"pass": bool(ok), "detail": str(detail)}
    print(("PASS" if ok else "FAIL"), name, detail)


raw = open(TILE, "rb").read()
sha_before = hashlib.sha256(raw).hexdigest()
tile = parse_opus(raw)  # raises on structural problems or AB inconsistency
check("opus_parsed", True, f"{tile.npx}x{tile.npy} px, {tile.n_points} pts, {list(tile.channels)}")
check("ab_identity", True, "enforced inside parse_opus (tol 1e-5)")
for k, a in tile.channels.items():
    check(f"finite_{k}", np.isfinite(a).all(), f"shape={a.shape} dtype={a.dtype}")
wn = tile.wavenumbers
check("axis_monotonic_desc", bool(np.all(np.diff(wn) < 0)), f"{wn[0]:.4f}->{wn[-1]:.4f}")
check("axis_range_mid_ir", 350 <= wn.min() and wn.max() <= 8000, "")

with h5py.File(CUBE, "r") as f:
    cube = np.moveaxis(f["sample/0"][()], 0, -1)
    cube_ref = np.moveaxis(f["reference/0"][()], 0, -1)
    cube_wn = f["wavenumbers"][()]
    cube_tim = json.loads(f["sample/0"].attrs["metadata"])["TIM"]
flip = lambda a: a.reshape(tile.npy, tile.npx, tile.n_points)[::-1]  # noqa: E731
check(
    "cube_sample_equals_tile_ScSm", np.array_equal(flip(tile.channels["ScSm"]).astype("f8"), cube)
)
check(
    "cube_ref_equals_tile_ScRf", np.array_equal(flip(tile.channels["ScRf"]).astype("f8"), cube_ref)
)
check("cube_wavenumbers_equal", np.array_equal(wn, cube_wn))
check("cube_timestamp_equal", cube_tim == tile.params["data_ScSm"]["TIM"], cube_tim)

spark = SparkSession.builder.getOrCreate()
schema = T.StructType(
    [
        T.StructField("spectrum_id", T.StringType(), False),
        T.StructField("source_sha256", T.StringType(), False),
        T.StructField("bronze_path", T.StringType(), False),
        T.StructField("pixel_index", T.IntegerType(), False),
        T.StructField("pixel_row", T.IntegerType(), False),
        T.StructField("pixel_col", T.IntegerType(), False),
        T.StructField("first_wavenumber_cm1", T.DoubleType(), False),
        T.StructField("last_wavenumber_cm1", T.DoubleType(), False),
        T.StructField("n_points", T.IntegerType(), False),
        T.StructField("absorbance", T.ArrayType(T.FloatType(), False), False),
        T.StructField("sample_single_channel", T.ArrayType(T.FloatType(), False), False),
        T.StructField("reference_single_channel", T.ArrayType(T.FloatType(), False), False),
        T.StructField("parser_version", T.StringType(), False),
    ]
)
rows = [
    (
        tile.spectrum_id(i),
        tile.source_sha256,
        TILE,
        i,
        i // tile.npx,
        i % tile.npx,
        float(tile.first_wavenumber),
        float(tile.last_wavenumber),
        int(tile.n_points),
        tile.channels["AB"][i].tolist(),
        tile.channels["ScSm"][i].tolist(),
        tile.channels["ScRf"][i].tolist(),
        PARSER_VERSION,
    )
    for i in range(tile.npx * tile.npy)
]
df = spark.createDataFrame(rows, schema)
df.write.format("delta").mode("error").save(OUT)

back = spark.read.format("delta").load(OUT)
n = back.count()
check("delta_rowcount", n == 1024, n)
check("spectrum_id_unique", back.select("spectrum_id").distinct().count() == n)
s = back.filter("pixel_index = 517").select("absorbance").first()[0]
check("roundtrip_values_exact", np.array_equal(np.array(s, dtype="f4"), tile.channels["AB"][517]))

sha_after = hashlib.sha256(open(TILE, "rb").read()).hexdigest()
check("bronze_source_unchanged", sha_before == sha_after == tile.source_sha256, sha_after[:16])
res["elapsed_s"] = round(time.time() - t0, 1)
res["all_pass"] = all(c["pass"] for c in res["checks"].values())
with open(RESULT, "w") as fh:
    json.dump(res, fh, indent=2)
print(json.dumps(res))
if not res["all_pass"]:
    raise SystemExit("one or more checks failed")
