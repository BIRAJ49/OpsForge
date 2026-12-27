"""Read-only STS role sessions, scoped inventory and public price estimates."""

import hmac
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from json import dumps, loads

import boto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError
from fastapi import HTTPException

from app.core.config import settings

READ_ACTIONS = [
    "ec2:DescribeInstances",
    "ec2:DescribeVolumes",
    "ec2:DescribeVpcs",
    "ec2:DescribeSubnets",
    "pricing:GetProducts",
]
CONFIG = Config(connect_timeout=2, read_timeout=3, retries={"total_max_attempts": 1})
SESSION_POLICY = dumps(
    {
        "Version": "2012-10-17",
        "Statement": [{"Effect": "Allow", "Action": READ_ACTIONS, "Resource": "*"}],
    }
)
MAX_RESOURCES = 100
PRICE_UNAVAILABLE = "Public price unavailable"


def external_id(user_id: int) -> str:
    # Separate purpose/domain from token signing; caller cannot select this value.
    return hmac.digest(
        settings.JWT_SECRET_KEY.encode(),
        f"infra-aws-role-v1:{user_id}".encode(),
        "sha256",
    ).hex()


def _client(session, name, region):
    return session.client(name, region_name=region, config=CONFIG)


def assume(connection, user_id):
    if not settings.INFRASTRUCTURE_AWS_ENABLED:
        raise HTTPException(503, "AWS read-only integration disabled")
    if connection is None:
        raise HTTPException(409, "Connect a read-only AWS role first")
    try:
        sts = _client(boto3.Session(), "sts", "us-east-1")
        result = sts.assume_role(
            RoleArn=connection.role_arn,
            RoleSessionName=f"opsforge-infra-{user_id}",
            ExternalId=external_id(user_id),
            DurationSeconds=900,
            Policy=SESSION_POLICY,
        )
        credentials = result["Credentials"]
        session = boto3.Session(
            aws_access_key_id=credentials["AccessKeyId"],
            aws_secret_access_key=credentials["SecretAccessKey"],
            aws_session_token=credentials["SessionToken"],
        )
        account = _client(session, "sts", "us-east-1").get_caller_identity()["Account"]
        if account != connection.role_arn.split(":")[4]:
            raise HTTPException(503, "AWS account identity mismatch")
        return session, account
    except (BotoCoreError, ClientError, KeyError) as exc:
        raise HTTPException(503, "Read-only AWS role unavailable") from exc


def _instances(page):
    return [
        {
            "id": item["InstanceId"],
            "kind": "EC2",
            "state": item["State"]["Name"],
            "detail": item["InstanceType"],
        }
        for reservation in page["Reservations"]
        for item in reservation["Instances"]
    ]


def _volumes(page):
    return [
        {
            "id": item["VolumeId"],
            "kind": "EBS",
            "state": item["State"],
            "detail": f"{item['VolumeType']} · {item['Size']} GiB",
        }
        for item in page["Volumes"]
    ]


def _networks(page, kind, key, id_key):
    return [
        {
            "id": item[id_key],
            "kind": kind,
            "state": item["State"],
            "detail": item["CidrBlock"],
        }
        for item in page[key]
    ]


def _vpcs(page):
    return _networks(page, "VPC", "Vpcs", "VpcId")


def _subnets(page):
    return _networks(page, "Subnet", "Subnets", "SubnetId")


def _inventory_group(client, operation, parser, label):
    try:
        # One bounded page per kind; an omitted continuation is never represented as complete.
        pages = client.get_paginator(operation).paginate(
            PaginationConfig={"PageSize": MAX_RESOURCES}
        )
        page = next(iter(pages))
        rows = parser(page)
        truncated = bool(page.get("NextToken")) or len(rows) > MAX_RESOURCES
        return {
            "kind": label,
            "status": "partial" if truncated else "ok",
            "items": rows[:MAX_RESOURCES],
        }
    except (BotoCoreError, ClientError, KeyError, StopIteration):
        return {"kind": label, "status": "unavailable", "items": []}


def inventory(connection, user_id):
    session, account = assume(connection, user_id)
    client = _client(session, "ec2", connection.region)
    groups = [
        _inventory_group(client, operation, parser, label)
        for operation, parser, label in (
            ("describe_instances", _instances, "EC2"),
            ("describe_volumes", _volumes, "EBS"),
            ("describe_vpcs", _vpcs, "VPC"),
            ("describe_subnets", _subnets, "Subnet"),
        )
    ]
    return {
        "account": account,
        "region": connection.region,
        "observed_at": datetime.now(UTC).isoformat(),
        "groups": groups,
    }


def _rates(price_list, unit):
    prices = set()
    for product in price_list:
        for term in loads(product).get("terms", {}).get("OnDemand", {}).values():
            for dim in term["priceDimensions"].values():
                if (
                    dim["unit"] == unit
                    and dim["beginRange"] == "0"
                    and dim["endRange"] == "Inf"
                ):
                    rate = Decimal(dim["pricePerUnit"]["USD"])
                    if rate.is_finite() and rate >= 0:
                        prices.add(rate)
    return prices


def _rate(client, region, fields, unit):
    filters = {"regionCode": region, **fields}
    try:
        result = client.get_products(
            ServiceCode="AmazonEC2",
            Filters=[
                {"Type": "TERM_MATCH", "Field": key, "Value": value}
                for key, value in filters.items()
            ],
            MaxResults=20,
        )
        prices = _rates(result["PriceList"], unit)
        if not result.get("NextToken") and len(prices) == 1:
            return prices.pop()
    except (BotoCoreError, ClientError, KeyError, ValueError, InvalidOperation):
        pass
    raise HTTPException(503, PRICE_UNAVAILABLE)


def quote(connection, user_id, payload):
    session, account = assume(connection, user_id)
    client = _client(session, "pricing", "us-east-1")
    hourly = _rate(
        client,
        connection.region,
        {
            "productFamily": "Compute Instance",
            "instanceType": payload.instance_type,
            "operatingSystem": "Linux",
            "tenancy": "Shared",
            "preInstalledSw": "NA",
            "capacitystatus": "Used",
            "operation": "RunInstances",
            "licenseModel": "No License required",
        },
        "Hrs",
    )
    storage_rate = (
        _rate(
            client,
            connection.region,
            {
                "productFamily": "Storage",
                "volumeApiName": "gp3",
            },
            "GB-Mo",
        )
        if payload.gp3_gib
        else Decimal(0)
    )
    compute = hourly * payload.instance_count * payload.hours
    storage = storage_rate * payload.gp3_gib
    return {
        "account": account,
        "region": connection.region,
        "observed_at": datetime.now(UTC).isoformat(),
        "currency": "USD",
        "hourly_rate": str(hourly),
        "gp3_rate": str(storage_rate) if payload.gp3_gib else None,
        "compute": str(compute.quantize(Decimal("0.01"))),
        "storage": str(storage.quantize(Decimal("0.01"))),
        "total": str((compute + storage).quantize(Decimal("0.01"))),
        "inputs": payload.model_dump(),
    }
