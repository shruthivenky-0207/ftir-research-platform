from ftir_platform.config import settings


def test_bucket_map_complete():
    assert set(settings.buckets) == {"bronze", "silver", "gold", "scripts"}
    assert all(settings.buckets.values())
