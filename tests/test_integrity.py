import hashlib
import io

from ftir_platform.integrity import (
    build_key,
    duplicate_groups,
    hash_stream,
    sha256_hex_to_b64,
)


def test_hash_stream_known_vector():
    sha, md5, n = hash_stream(io.BytesIO(b"abc"))
    assert sha == "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"
    assert md5 == "900150983cd24fb0d6963f7d28e17f72"
    assert n == 3


def test_hash_stream_chunk_iterable_matches_file():
    data = bytes(range(256)) * 50000
    assert hash_stream(io.BytesIO(data)) == hash_stream([data[:7], data[7:999], data[999:]])
    assert hash_stream(io.BytesIO(data))[0] == hashlib.sha256(data).hexdigest()


def test_sha256_b64():
    assert sha256_hex_to_b64(hashlib.sha256(b"").hexdigest()) == (
        "47DEQpj8HBSa+/TImW+5JCeuQeRkm5NMpJWZG3hSuFU="
    )


def test_build_key_preserves_structure_and_escapes_slash():
    assert build_key("raw/ftir_samples/", ["A", "B 1", "x.spa"]) == "raw/ftir_samples/A/B 1/x.spa"
    assert "/" not in build_key("p", ["a/b"]).split("p/", 1)[1]


def test_duplicate_groups():
    rows = [{"m": "1"}, {"m": "1"}, {"m": "2"}, {"m": ""}, {"m": ""}]
    g = duplicate_groups(rows, "m")
    assert list(g) == ["1"] and len(g["1"]) == 2
