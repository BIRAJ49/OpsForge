from json import dumps, loads
from unittest.mock import Mock

import pytest
from botocore.exceptions import ClientError
from fastapi import HTTPException

from app.schemas.infrastructure import AwsConnection, PriceRequest
from app.services import infrastructure_aws as aws
from app.tests.test_project_operations import _token

BASE = "/api/infrastructure"
ROLE = {
    "role_arn": "arn:aws:iam::123456789012:role/OpsForgeReadOnly",
    "region": "eu-north-1",
}
PLAN = {
    "format_version": "1.2",
    "terraform_version": "1.9.0",
    "changes": [{"resource_type": "aws_instance", "action": "replace", "count": 2}],
}


def headers(client, name):
    return {"Authorization": f"Bearer {_token(client, name + '@example.com')}"}


def test_workspace_persistence_and_scope(client, monkeypatch):
    monkeypatch.setattr(aws.settings, "INFRASTRUCTURE_AWS_ENABLED", False)
    owner = headers(client, "infra-owner")
    other = headers(client, "infra-other")
    path = BASE + "/aws-connection"
    initial = client.get(path, headers=owner)
    assert initial.headers["Cache-Control"] == "no-store"
    data = initial.json()["data"]
    assert data["connection"] is None
    assert data["enabled"] is False
    assert (
        data["external_id"]
        != client.get(path, headers=other).json()["data"]["external_id"]
    )
    assert (
        client.put(path, headers=owner, json={**ROLE, "secret": "private"}).status_code
        == 422
    )
    assert (
        client.put(
            path,
            headers=owner,
            json={**ROLE, "role_arn": "arn:aws:iam::123456789012:role/Admin"},
        ).status_code
        == 422
    )
    assert (
        client.put(path, headers=owner, json=ROLE).json()["data"]["connection"] == ROLE
    )
    assert client.get(path, headers=owner).json()["data"]["connection"] == ROLE
    assert client.get(path, headers=other).json()["data"]["connection"] is None
    assert client.get(BASE + "/aws-inventory", headers=owner).status_code == 503
    monkeypatch.setattr(aws.settings, "INFRASTRUCTURE_AWS_ENABLED", True)
    assert client.get(BASE + "/aws-inventory", headers=other).status_code == 409
    assert client.delete(path, headers=owner).json()["data"]["connection"] is None

    plan_path = BASE + "/plan-summary"
    assert client.get(plan_path, headers=owner).json()["data"]["plan"] is None
    assert (
        client.put(
            plan_path, headers=owner, json={**PLAN, "values": {"password": "private"}}
        ).status_code
        == 422
    )
    assert (
        client.put(
            plan_path, headers=owner, json={**PLAN, "changes": PLAN["changes"] * 2}
        ).status_code
        == 422
    )
    assert (
        client.put(plan_path, headers=owner, json=PLAN).json()["data"]["plan"][
            "summary"
        ]
        == PLAN
    )
    assert (
        client.get(plan_path, headers=owner).json()["data"]["plan"]["summary"] == PLAN
    )
    assert client.get(plan_path, headers=other).json()["data"]["plan"] is None
    assert client.delete(plan_path, headers=owner).json()["data"] == {"plan": None}


def denial():
    return ClientError(
        {"Error": {"Code": "AccessDenied", "Message": "private"}}, "Read"
    )


@pytest.fixture
def aws_clients(monkeypatch):
    monkeypatch.setattr(aws.settings, "INFRASTRUCTURE_AWS_ENABLED", True)
    sts = Mock()
    sts.assume_role.return_value = {
        "Credentials": {
            "AccessKeyId": "key",
            "SecretAccessKey": "secret",
            "SessionToken": "token",
        }
    }
    sts.get_caller_identity.return_value = {"Account": "123456789012"}
    ec2 = Mock()
    pricing = Mock()
    session = Mock()
    session.client.side_effect = lambda name, **kwargs: {
        "sts": sts,
        "ec2": ec2,
        "pricing": pricing,
    }[name]
    factory = Mock(return_value=session)
    monkeypatch.setattr(aws.boto3, "Session", factory)
    return sts, ec2, pricing, factory


def test_inventory_uses_only_bounded_read_actions(aws_clients):
    sts, ec2, _, factory = aws_clients
    pages = {
        "describe_instances": {
            "Reservations": [
                {
                    "Instances": [
                        {
                            "InstanceId": "i-1",
                            "InstanceType": "t3.micro",
                            "State": {"Name": "running"},
                        }
                    ]
                }
            ],
            "NextToken": "next",
        },
        "describe_volumes": {
            "Volumes": [
                {
                    "VolumeId": "vol-1",
                    "State": "in-use",
                    "VolumeType": "gp3",
                    "Size": 30,
                }
            ]
        },
        "describe_vpcs": {
            "Vpcs": [
                {"VpcId": "vpc-1", "State": "available", "CidrBlock": "10.0.0.0/16"}
            ]
        },
        "describe_subnets": {
            "Subnets": [
                {
                    "SubnetId": "subnet-1",
                    "State": "available",
                    "CidrBlock": "10.0.1.0/24",
                }
            ]
        },
    }

    def paginator(operation):
        result = Mock()
        result.paginate.side_effect = (
            lambda **kw: iter([pages[operation]])
            if kw == {"PaginationConfig": {"PageSize": 100}}
            else iter([])
        )
        return result

    ec2.get_paginator.side_effect = paginator
    connection = AwsConnection(**ROLE)
    result = aws.inventory(connection, 13)
    assert result["account"] == "123456789012"
    assert result["region"] == ROLE["region"]
    assert [group["status"] for group in result["groups"]] == [
        "partial",
        "ok",
        "ok",
        "ok",
    ]
    assert [group["items"][0]["id"] for group in result["groups"]] == [
        "i-1",
        "vol-1",
        "vpc-1",
        "subnet-1",
    ]
    params = sts.assume_role.call_args.kwargs
    assert params["ExternalId"] == aws.external_id(13)
    assert params["DurationSeconds"] == 900
    assert loads(params["Policy"])["Statement"][0]["Action"] == aws.READ_ACTIONS
    assert factory.call_args.kwargs["aws_session_token"] == "token"
    assert "secret" not in str(result)
    ec2.get_paginator.side_effect = denial()
    assert all(
        group["status"] == "unavailable"
        for group in aws.inventory(connection, 13)["groups"]
    )
    sts.get_caller_identity.return_value = {"Account": "000000000000"}
    with pytest.raises(HTTPException, match="identity mismatch"):
        aws.assume(connection, 13)
    sts.assume_role.side_effect = denial()
    with pytest.raises(HTTPException, match="role unavailable"):
        aws.assume(connection, 13)


def rate(unit, value):
    return dumps(
        {
            "terms": {
                "OnDemand": {
                    "term": {
                        "priceDimensions": {
                            "a": {
                                "unit": unit,
                                "beginRange": "0",
                                "endRange": "Inf",
                                "pricePerUnit": {"USD": value},
                            }
                        }
                    }
                }
            }
        }
    )


def test_quote_only_uses_unambiguous_public_prices(aws_clients):
    _, _, pricing, _ = aws_clients
    connection = AwsConnection(**ROLE)
    payload = PriceRequest(
        instance_type="t3.micro", instance_count=2, hours=10, gp3_gib=30
    )
    pricing.get_products.side_effect = [
        {"PriceList": [rate("Hrs", "0.02")]},
        {"PriceList": [rate("GB-Mo", "0.08")]},
    ]
    result = aws.quote(connection, 13, payload)
    assert result["compute"] == "0.40"
    assert result["storage"] == "2.40"
    assert result["total"] == "2.80"
    assert all(
        any(
            f["Field"] == "regionCode" and f["Value"] == ROLE["region"]
            for f in call.kwargs["Filters"]
        )
        for call in pricing.get_products.call_args_list
    )
    pricing.get_products.side_effect = None
    pricing.get_products.return_value = {"PriceList": [rate("Hrs", "0.02")]}
    assert (
        aws.quote(connection, 13, payload.model_copy(update={"gp3_gib": 0}))["gp3_rate"]
        is None
    )
    for response in (
        {"PriceList": []},
        {"PriceList": [rate("Hrs", "0.02"), rate("Hrs", "0.03")]},
        {"PriceList": [rate("Hrs", "0.02")], "NextToken": "next"},
        {"PriceList": [rate("Hrs", "NaN"), rate("GB-Mo", "0.08")]},
        {"PriceList": ["invalid-json"]},
    ):
        pricing.get_products.return_value = response
        with pytest.raises(HTTPException, match=aws.PRICE_UNAVAILABLE):
            aws.quote(connection, 13, payload)
    pricing.get_products.side_effect = denial()
    with pytest.raises(HTTPException, match=aws.PRICE_UNAVAILABLE):
        aws.quote(connection, 13, payload)


def test_live_api_returns_actual_observations(client, monkeypatch, aws_clients):
    _, ec2, pricing, _ = aws_clients
    owner = headers(client, "infra-live")
    assert (
        client.put(BASE + "/aws-connection", json=ROLE, headers=owner).status_code
        == 200
    )
    ec2.get_paginator.side_effect = denial()
    result = client.get(BASE + "/aws-inventory", headers=owner)
    assert result.status_code == 200
    assert result.json()["data"]["groups"][0]["status"] == "unavailable"
    pricing.get_products.return_value = {"PriceList": [rate("Hrs", "0.02")]}
    response = client.post(
        BASE + "/aws-estimate",
        headers=owner,
        json={
            "instance_type": "t3.micro",
            "instance_count": 1,
            "hours": 10,
            "gp3_gib": 0,
        },
    )
    assert response.status_code == 200
    assert response.json()["data"]["total"] == "0.20"
    assert (
        client.post(
            BASE + "/aws-estimate",
            headers=owner,
            json={
                "instance_type": "t3.micro",
                "instance_count": -1,
                "hours": 10,
                "gp3_gib": 0,
            },
        ).status_code
        == 422
    )
