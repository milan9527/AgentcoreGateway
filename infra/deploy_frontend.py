"""
Deploy frontend to S3 + CloudFront with Origin Access Control (OAC).
S3 bucket is NOT public — only CloudFront can access it via OAC.
"""

import boto3
import json
import time
import mimetypes
import os
import uuid

REGION = "us-east-1"
BUCKET_NAME = f"nexus-gaming-frontend-{uuid.uuid4().hex[:8]}"
DIST_DIR = os.path.join(os.path.dirname(__file__), "..", "frontend", "dist")

s3 = boto3.client("s3", region_name=REGION)
cf = boto3.client("cloudfront", region_name=REGION)
sts = boto3.client("sts", region_name=REGION)

account_id = sts.get_caller_identity()["Account"]


def create_bucket():
    """Create S3 bucket with all public access blocked."""
    print(f"Creating S3 bucket: {BUCKET_NAME}")
    try:
        s3.create_bucket(Bucket=BUCKET_NAME)
    except s3.exceptions.BucketAlreadyOwnedByYou:
        print("  Bucket already exists")

    # Block ALL public access
    s3.put_public_access_block(
        Bucket=BUCKET_NAME,
        PublicAccessBlockConfiguration={
            "BlockPublicAcls": True,
            "IgnorePublicAcls": True,
            "BlockPublicPolicy": True,
            "RestrictPublicBuckets": True,
        },
    )
    print("  ✅ All public access blocked")
    return BUCKET_NAME


def upload_files():
    """Upload built frontend files to S3."""
    print(f"Uploading files from {DIST_DIR}")
    count = 0
    for root, dirs, files in os.walk(DIST_DIR):
        for fname in files:
            filepath = os.path.join(root, fname)
            key = os.path.relpath(filepath, DIST_DIR)
            content_type, _ = mimetypes.guess_type(filepath)
            if not content_type:
                content_type = "application/octet-stream"
            # Set long cache for hashed assets, no-cache for index.html
            cache = "public, max-age=31536000, immutable" if "/assets/" in key else "no-cache"
            s3.upload_file(
                filepath, BUCKET_NAME, key,
                ExtraArgs={"ContentType": content_type, "CacheControl": cache},
            )
            count += 1
    print(f"  ✅ Uploaded {count} files")


def create_oac():
    """Create CloudFront Origin Access Control for S3."""
    oac_name = f"nexus-gaming-oac-{uuid.uuid4().hex[:6]}"
    print(f"Creating OAC: {oac_name}")
    resp = cf.create_origin_access_control(
        OriginAccessControlConfig={
            "Name": oac_name,
            "Description": "OAC for Nexus Gaming frontend S3 bucket",
            "SigningProtocol": "sigv4",
            "SigningBehavior": "always",
            "OriginAccessControlOriginType": "s3",
        }
    )
    oac_id = resp["OriginAccessControl"]["Id"]
    print(f"  ✅ OAC created: {oac_id}")
    return oac_id


def create_distribution(oac_id):
    """Create CloudFront distribution with OAC pointing to S3."""
    s3_origin = f"{BUCKET_NAME}.s3.{REGION}.amazonaws.com"
    caller_ref = str(int(time.time()))

    print(f"Creating CloudFront distribution...")
    resp = cf.create_distribution(
        DistributionConfig={
            "CallerReference": caller_ref,
            "Comment": "Nexus Gaming Platform Frontend",
            "Enabled": True,
            "DefaultRootObject": "index.html",
            "Origins": {
                "Quantity": 1,
                "Items": [
                    {
                        "Id": "S3Origin",
                        "DomainName": s3_origin,
                        "OriginAccessControlId": oac_id,
                        "S3OriginConfig": {
                            "OriginAccessIdentity": "",
                        },
                    }
                ],
            },
            "DefaultCacheBehavior": {
                "TargetOriginId": "S3Origin",
                "ViewerProtocolPolicy": "redirect-to-https",
                "AllowedMethods": {
                    "Quantity": 2,
                    "Items": ["GET", "HEAD"],
                    "CachedMethods": {"Quantity": 2, "Items": ["GET", "HEAD"]},
                },
                "CachePolicyId": "658327ea-f89d-4fab-a63d-7e88639e58f6",  # CachingOptimized
                "Compress": True,
            },
            "CustomErrorResponses": {
                "Quantity": 1,
                "Items": [
                    {
                        "ErrorCode": 403,
                        "ResponsePagePath": "/index.html",
                        "ResponseCode": "200",
                        "ErrorCachingMinTTL": 10,
                    }
                ],
            },
            "PriceClass": "PriceClass_100",
            "ViewerCertificate": {
                "CloudFrontDefaultCertificate": True,
            },
        }
    )
    dist = resp["Distribution"]
    dist_id = dist["Id"]
    domain = dist["DomainName"]
    print(f"  ✅ Distribution created: {dist_id}")
    print(f"  ✅ Domain: https://{domain}")
    return dist_id, domain


def set_bucket_policy(dist_id):
    """Set S3 bucket policy to allow only CloudFront OAC access."""
    policy = {
        "Version": "2012-10-17",
        "Statement": [
            {
                "Sid": "AllowCloudFrontServicePrincipalReadOnly",
                "Effect": "Allow",
                "Principal": {"Service": "cloudfront.amazonaws.com"},
                "Action": "s3:GetObject",
                "Resource": f"arn:aws:s3:::{BUCKET_NAME}/*",
                "Condition": {
                    "StringEquals": {
                        "AWS:SourceArn": f"arn:aws:cloudfront::{account_id}:distribution/{dist_id}"
                    }
                },
            }
        ],
    }
    s3.put_bucket_policy(Bucket=BUCKET_NAME, Policy=json.dumps(policy))
    print(f"  ✅ Bucket policy set — only CloudFront distribution {dist_id} can access")


def main():
    print("=" * 60)
    print("🎮 Nexus Gaming — Frontend Deployment (S3 + CloudFront + OAC)")
    print("=" * 60)

    # 1. Create S3 bucket (no public access)
    create_bucket()

    # 2. Upload built files
    upload_files()

    # 3. Create OAC
    oac_id = create_oac()

    # 4. Create CloudFront distribution
    dist_id, domain = create_distribution(oac_id)

    # 5. Set bucket policy for OAC
    set_bucket_policy(dist_id)

    # 6. Save deployment info
    deploy_info = {
        "bucket": BUCKET_NAME,
        "distribution_id": dist_id,
        "domain": domain,
        "url": f"https://{domain}",
        "oac_id": oac_id,
        "region": REGION,
    }
    with open(os.path.join(os.path.dirname(__file__), "frontend_deploy.json"), "w") as f:
        json.dump(deploy_info, f, indent=2)

    print()
    print("=" * 60)
    print(f"✅ Frontend deployed!")
    print(f"   URL: https://{domain}")
    print(f"   S3:  s3://{BUCKET_NAME} (no public access)")
    print(f"   CF:  {dist_id} (OAC: {oac_id})")
    print()
    print("   Note: CloudFront takes ~5-10 min to fully propagate.")
    print("   Update Cognito callback URL to include the CloudFront domain.")
    print("=" * 60)


if __name__ == "__main__":
    main()
