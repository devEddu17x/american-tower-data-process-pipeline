"""
API Gateway HTTP API v2 Lambda Proxy for American Tower del Peru Production Web.

Routes:
  GET  /ping        -> Checks SageMaker Serverless Endpoint status (DescribeEndpoint)
  POST /invocations -> Invokes SageMaker Serverless Endpoint (sagemaker-runtime:InvokeEndpoint)
  GET  /districts   -> Serves real 1,890 district 2026-T1 features & predictions from S3 Gold
"""

import json
import os

import boto3
from botocore.exceptions import ClientError

REGION = os.environ.get("AWS_REGION", "us-east-1")
ENDPOINT_NAME = os.environ["SAGEMAKER_ENDPOINT_NAME"]
GOLD_BUCKET = os.environ["GOLD_BUCKET"]
DISTRICTS_KEY = os.environ.get("DISTRICTS_JSON_KEY", "web_api/districts_latest.json")

sm_client = boto3.client("sagemaker", region_name=REGION)
sm_runtime = boto3.client("sagemaker-runtime", region_name=REGION)
s3_client = boto3.client("s3", region_name=REGION)

_DISTRICTS_CACHE = None

# CORS headers are injected cleanly by AWS Lambda Function URL & API Gateway HTTP v2.
# Returning Access-Control-Allow-Origin here would emit duplicate headers and break browser fetch().
JSON_HEADERS = {
    "Content-Type": "application/json",
}


def json_response(status: int, body):
    return {
        "statusCode": status,
        "headers": JSON_HEADERS,
        "body": body if isinstance(body, str) else json.dumps(body, ensure_ascii=False),
    }


def handle_ping():
    try:
        desc = sm_client.describe_endpoint(EndpointName=ENDPOINT_NAME)
        return json_response(
            200,
            {
                "status": "ok" if desc["EndpointStatus"] == "InService" else "starting",
                "endpoint_name": ENDPOINT_NAME,
                "endpoint_status": desc["EndpointStatus"],
                "last_modified": desc["LastModifiedTime"].isoformat(),
            },
        )
    except ClientError as exc:
        return json_response(
            503,
            {
                "status": "unavailable",
                "endpoint_name": ENDPOINT_NAME,
                "error": exc.response["Error"]["Message"],
            },
        )


def handle_invocations(raw_body: str):
    if not raw_body:
        return json_response(400, {"error": "Empty request body."})
    try:
        resp = sm_runtime.invoke_endpoint(
            EndpointName=ENDPOINT_NAME,
            ContentType="application/json",
            Accept="application/json",
            Body=raw_body.encode("utf-8"),
        )
        payload = resp["Body"].read().decode("utf-8")
        return json_response(200, payload)
    except ClientError as exc:
        return json_response(
            502,
            {
                "error": "SageMaker invocation error",
                "detail": exc.response["Error"]["Message"],
            },
        )
    except Exception as exc:
        return json_response(
            500,
            {
                "error": "Unexpected proxy error",
                "detail": f"{type(exc).__name__}: {exc}",
            },
        )


def handle_districts():
    global _DISTRICTS_CACHE
    if _DISTRICTS_CACHE is None:
        try:
            obj = s3_client.get_object(Bucket=GOLD_BUCKET, Key=DISTRICTS_KEY)
            _DISTRICTS_CACHE = obj["Body"].read().decode("utf-8")
        except ClientError as exc:
            return json_response(
                404,
                {
                    "error": "Districts dataset not published yet",
                    "s3_uri": f"s3://{GOLD_BUCKET}/{DISTRICTS_KEY}",
                    "detail": exc.response["Error"]["Message"],
                },
            )
    return {
        "statusCode": 200,
        "headers": {
            **JSON_HEADERS,
            "Cache-Control": "public, max-age=300",
        },
        "body": _DISTRICTS_CACHE,
    }


def handler(event, context):
    method = (
        event.get("requestContext", {}).get("http", {}).get("method")
        or event.get("httpMethod", "GET")
    ).upper()
    path = (
        event.get("rawPath")
        or event.get("path")
        or "/"
    ).rstrip("/")

    if method == "OPTIONS":
        return {"statusCode": 204, "headers": {}, "body": ""}

    if path.endswith("/ping") and method == "GET":
        return handle_ping()

    if path.endswith("/invocations") and method == "POST":
        return handle_invocations(event.get("body") or "")

    if path.endswith("/districts") and method == "GET":
        return handle_districts()

    return json_response(404, {"error": f"Route not found: {method} {path}"})
