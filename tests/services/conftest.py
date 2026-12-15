import boto3
import pytest
from botocore.stub import Stubber

from davo.services.s3sync.storage import Bucket


@pytest.fixture(name="stubbed_s3")
def _stubbed_s3():
    client = boto3.client(
        "s3",
        region_name="us-east-1",
        aws_access_key_id="test",
        aws_secret_access_key="test",
    )
    with Stubber(client) as stub:
        yield Bucket(client, "test-bucket"), stub
        stub.assert_no_pending_responses()
