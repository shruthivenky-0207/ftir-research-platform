"""Live, read-only authentication smoke tests (marked `cloud`)."""

import pytest

from ftir_platform.clients import aws_session, databricks_client, s3_client
from ftir_platform.config import settings

pytestmark = pytest.mark.cloud


def test_aws_identity():
    ident = aws_session().client("sts").get_caller_identity()
    assert ident["Account"].isdigit()


@pytest.mark.parametrize("tier", ["bronze", "silver", "gold", "scripts"])
def test_bucket_reachable(tier):
    s3_client().head_bucket(Bucket=settings.buckets[tier])


def test_databricks_identity():
    assert databricks_client().current_user.me().user_name
