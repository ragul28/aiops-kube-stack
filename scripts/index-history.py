"""Run once as the sandbox operator after creating the history index."""
import os
import boto3

db = boto3.client("dynamodb",region_name=os.environ["AWS_REGION"])
table = os.environ["TABLE"]
for page in db.get_paginator("scan").paginate(
    TableName=table, ProjectionExpression="id,created",
    FilterExpression="attribute_not_exists(history_partition) AND attribute_exists(report)"
):
    for item in page["Items"]:
        db.update_item(
            TableName=table, Key={"id": item["id"]},
            ConditionExpression="attribute_exists(id) AND attribute_not_exists(history_partition)",
            UpdateExpression="SET history_partition=:p, history_order=:o",
            ExpressionAttributeValues={
                ":p": {"S": "reports"},
                ":o": {"S": item["created"]["S"] + "#" + item["id"]["S"]},
            },
        )
        print(item["id"]["S"])
