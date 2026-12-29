import json
import os
from urllib.parse import unquote_plus

import boto3

table = boto3.resource("dynamodb").Table(os.environ["TABLE_NAME"])
sns = boto3.client("sns")


def handler(event, context):
    failures = []
    for message in event["Records"]:
        try:
            # S3 test events have no "Records" key, so they are skipped.
            for record in json.loads(message["body"]).get("Records", []):
                process(record)
        except Exception as error:
            print(f"Failed {message['messageId']}: {error}")
            failures.append({"itemIdentifier": message["messageId"]})
    return {"batchItemFailures": failures}


def process(record):
    key = unquote_plus(record["s3"]["object"]["key"])
    _, file_id, name = key.split("/", 2)
    size = record["s3"]["object"]["size"]
    table.put_item(Item={"file_id": file_id, "name": name, "size_bytes": size})
    sns.publish(
        TopicArn=os.environ["TOPIC_ARN"],
        Subject="File processed",
        Message=f"{name} ({size} bytes) was processed. ID: {file_id}",
    )
