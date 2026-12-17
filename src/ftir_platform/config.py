"""Central, secret-free configuration. Values come from env / .env (profiles + names only)."""

from __future__ import annotations

import os
from dataclasses import dataclass

from dotenv import load_dotenv

load_dotenv()


@dataclass(frozen=True)
class Settings:
    aws_profile: str = os.getenv("AWS_PROFILE", "ftir-research")
    aws_region: str = os.getenv("AWS_REGION", "us-east-1")
    bronze_bucket: str = os.getenv("FTIR_BRONZE_BUCKET", "qsd-ftir-bronze")
    silver_bucket: str = os.getenv("FTIR_SILVER_BUCKET", "qsd-ftir-silver")
    gold_bucket: str = os.getenv("FTIR_GOLD_BUCKET", "qsd-ftir-gold")
    scripts_bucket: str = os.getenv("FTIR_SCRIPTS_BUCKET", "qsd-ftir-scripts")
    databricks_profile: str = os.getenv("DATABRICKS_CONFIG_PROFILE", "HOUSE_OF_MINDS_FREE")
    gdrive_folder_id: str = os.getenv("GDRIVE_SOURCE_FOLDER_ID", "")

    @property
    def buckets(self) -> dict[str, str]:
        return {
            "bronze": self.bronze_bucket,
            "silver": self.silver_bucket,
            "gold": self.gold_bucket,
            "scripts": self.scripts_bucket,
        }


settings = Settings()
