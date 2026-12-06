import os
from functools import lru_cache

import boto3
from botocore.config import Config
from fastapi import HTTPException


MAX_FILE_BYTES = 10 * 1024 * 1024

CASE_QUOTA_BYTES = 100 * 1024 * 1024

SIGNED_URL_SECONDS = 300


@lru_cache
def storage_client():
    return boto3.client("s3", region_name="ap-south-1", endpoint_url=os.getenv("CASELOOP_STORAGE_ENDPOINT"),
                        config=Config(signature_version="s3v4", retries={"max_attempts": 2}))


def storage_bucket():
    bucket = os.getenv("CASELOOP_STORAGE_BUCKET")
    if not bucket:
        raise HTTPException(503, "Document storage is unavailable.")
    return bucket
