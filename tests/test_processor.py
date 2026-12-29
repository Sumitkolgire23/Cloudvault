import json
import os
import sys
from unittest.mock import MagicMock

os.environ.update(TABLE_NAME="t", TOPIC_ARN="arn:test", AWS_DEFAULT_REGION="ap-south-1")
sys.path.insert(0, "lambdas")
import processor  # noqa: E402


def message(body):
    return {"Records": [{"messageId": "1", "body": body}]}


def test_processes_upload(monkeypatch):
    table, sns = MagicMock(), MagicMock()
    monkeypatch.setattr(processor, "table", table)
    monkeypatch.setattr(processor, "sns", sns)
    body = {"Records": [{"s3": {"object": {"key": "uploads/abc/my+file.txt", "size": 5}}}]}
    assert processor.handler(message(json.dumps(body)), None) == {"batchItemFailures": []}
    table.put_item.assert_called_once_with(
        Item={"file_id": "abc", "name": "my file.txt", "size_bytes": 5})
    sns.publish.assert_called_once()


def test_bad_message_is_retried():
    result = processor.handler(message("not json"), None)
    assert result == {"batchItemFailures": [{"itemIdentifier": "1"}]}
