"""Check S3 public access controls or exercise synthetic objects in staging only."""
import argparse
import os
import secrets
import sys
from uuid import uuid4

import boto3
from botocore import UNSIGNED
from botocore.config import Config
from botocore.exceptions import ClientError

from api.utils.image_storage import DEFAULT_BUCKETS, hd_object_key, image_buckets

FLAGS = ("BlockPublicAcls", "IgnorePublicAcls", "BlockPublicPolicy", "RestrictPublicBuckets")


def check_controls(client, bucket):
    flags = client.get_public_access_block(Bucket=bucket)["PublicAccessBlockConfiguration"]
    if not all(flags.get(flag) is True for flag in FLAGS):
        raise RuntimeError("incomplete public access block")
    try:
        policy = client.get_bucket_policy_status(Bucket=bucket)["PolicyStatus"]
    except ClientError as exc:
        if exc.response["Error"]["Code"] != "NoSuchBucketPolicy":
            raise
    else:
        if policy.get("IsPublic") is not False:
            raise RuntimeError("public bucket policy")
    acl = client.get_bucket_acl(Bucket=bucket)
    if any(grant["Grantee"]["Type"] == "Group" for grant in acl["Grants"]):
        raise RuntimeError("review bucket group grants")


def check_object(client, anonymous, bucket, key):
    ref = {"Bucket": bucket, "Key": key}
    data = secrets.token_bytes(32)
    result = client.put_object(**ref, Body=data)
    try:
        if client.get_object(**ref)["Body"].read() != data:
            raise RuntimeError("unexpected read result")
        try:
            anonymous.get_object(**ref)["Body"].close()
        except ClientError as exc:
            if exc.response["Error"]["Code"] != "AccessDenied" or (
                exc.response["ResponseMetadata"]["HTTPStatusCode"] != 403
            ):
                raise
        else:
            raise RuntimeError("anonymous read allowed")
    finally:
        if "VersionId" in result:
            ref["VersionId"] = result["VersionId"]
        client.delete_object(**ref)


def check_staging(client, anonymous, buckets):
    if set(buckets).intersection(DEFAULT_BUCKETS):
        raise ValueError("staging checks require separate buckets")
    image_id = secrets.token_hex(12)
    for variant, bucket, key in (
        ("original", buckets[0], f"{image_id}.png"),
        ("HD", buckets[0], hd_object_key(image_id, str(uuid4()))),
        ("preview", buckets[1], f"{image_id}.png"),
    ):
        check_object(client, anonymous, bucket, key)
        print(f"{variant} signed read/write/delete and anonymous denial passed")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--staging-objects", action="store_true",
                        help="write and delete synthetic objects using staging app credentials")
    args = parser.parse_args()
    buckets = image_buckets(os.environ)
    client = boto3.client("s3", region_name="us-west-1")
    if args.staging_objects:
        anonymous = boto3.client("s3", region_name="us-west-1", config=Config(signature_version=UNSIGNED))
        check_staging(client, anonymous, buckets)
    else:
        for variant, bucket in zip(("original", "preview"), buckets):
            check_controls(client, bucket)
            print(f"{variant} bucket controls passed")


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(f"Storage verification failed ({type(exc).__name__})", file=sys.stderr)
        sys.exit(1)
