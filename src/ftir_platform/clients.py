"""Authenticated client factories. Credentials are resolved by the SDKs from CLI login caches
(`aws login`, `databricks auth login`); nothing secret is read from or written to the repo."""

from __future__ import annotations

import boto3
from botocore.config import Config
from databricks.sdk import WorkspaceClient

from .config import settings

_BOTO_CFG = Config(retries={"max_attempts": 10, "mode": "adaptive"})


def aws_session() -> boto3.Session:
    # Use the named profile only where it exists (laptop); elsewhere (EC2) use the default
    # credential chain, i.e. the instance role.
    profile = settings.aws_profile or None
    if profile and profile not in boto3.Session().available_profiles:
        profile = None
    return boto3.Session(profile_name=profile, region_name=settings.aws_region)


def s3_client():
    return aws_session().client("s3", config=_BOTO_CFG)


def databricks_client() -> WorkspaceClient:
    return WorkspaceClient(profile=settings.databricks_profile)
