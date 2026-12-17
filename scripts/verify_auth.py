"""Phase 1 auth check: python -m / .venv/bin/python scripts/verify_auth.py  (read-only)."""

from __future__ import annotations

import sys

from botocore.exceptions import ClientError

from ftir_platform.clients import aws_session, databricks_client, s3_client
from ftir_platform.config import settings


def main() -> int:
    ok = True
    ident = aws_session().client("sts").get_caller_identity()
    print(f"AWS  account={ident['Account']} arn={ident['Arn']} region={settings.aws_region}")
    s3 = s3_client()
    for tier, bucket in settings.buckets.items():
        try:
            s3.head_bucket(Bucket=bucket)
            print(f"  [OK]   {tier:<8} s3://{bucket}")
        except ClientError as exc:
            ok = False
            print(f"  [FAIL] {tier:<8} s3://{bucket}: {exc.response['Error']['Code']}")
    w = databricks_client()
    me = w.current_user.me()
    print(f"DBX  host={w.config.host} user={me.user_name}")
    print(f"     metastore={w.metastores.current().metastore_id}")
    print(f"     catalogs={[c.name for c in w.catalogs.list()]}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
