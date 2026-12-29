# CloudVault

A file-ingestion API on AWS, written entirely in Python: FastAPI on ECS Fargate, with infrastructure defined using AWS CDK.

![Python](https://img.shields.io/badge/Python-3.12-blue) ![AWS CDK](https://img.shields.io/badge/AWS-CDK%20v2-orange) ![License](https://img.shields.io/badge/License-MIT-green)

## Architecture

```mermaid
flowchart LR
    U[Client] -->|HTTPS| CF[CloudFront] --> ALB[Load Balancer] --> API[ECS Fargate<br/>FastAPI]
    API --> RDS[(RDS PostgreSQL)]
    API --> DDB[(DynamoDB)]
    U -->|presigned URL| S3[(S3)]
    S3 --> Q[SQS] --> L[Lambda] --> DDB
    L --> SNS[SNS email]
    Q -.failures.-> DLQ[DLQ] --> CW[CloudWatch alarm] --> SNS
```

## AWS services

| Service | Role |
|---|---|
| ECS Fargate, ECR | Runs the containerised API, scales 1–4 tasks on CPU |
| RDS PostgreSQL | File records, in private subnets |
| S3 | File storage through presigned uploads |
| SQS, Lambda | Asynchronous processing with a dead-letter queue |
| DynamoDB | Processing results |
| SNS, CloudWatch | Notifications, logs and failure alarm |
| Secrets Manager, IAM | Credentials and scoped permissions |
| VPC, ALB, CloudFront | Networking and HTTPS entry point |

## Deploy

Requirements: Python 3.12, Node.js (current LTS), Docker (running) and configured AWS credentials.

```bash
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements-dev.txt
npx aws-cdk bootstrap              # once per account and region
npx aws-cdk deploy -c email=you@example.com
```

Confirm the SNS subscription email to receive notifications.

## Usage

```bash
export API_URL=<ApiUrl output>
export API_KEY=$(aws secretsmanager get-secret-value --secret-id <ApiKeySecretArn output> --query SecretString --output text)

curl -X POST $API_URL/files -H "x-api-key: $API_KEY" \
  -H "Content-Type: application/json" -d '{"name":"notes.txt"}'

curl -X PUT --upload-file notes.txt "<upload_url>"

curl $API_URL/files/<id> -H "x-api-key: $API_KEY"
```

| Method | Path | Auth | Description |
|---|---|---|---|
| GET | `/health` | No | Health check |
| POST | `/files` | API key | Create a record and get an upload URL |
| GET | `/files/{id}` | API key | Get status and result |

## Tests

```bash
pytest -q
```

## Cost and cleanup

**This stack is not free.** The NAT gateway, load balancer, Fargate task and RDS instance bill while they exist. Set an AWS budget alert, and remove everything when done:

```bash
npx aws-cdk destroy
```

Destroying deletes all stored files and data.

## Before production use

- The load balancer also accepts plain HTTP directly. Restrict it to CloudFront and add TLS to the origin.
- Replace the shared API key with per-user authentication such as Amazon Cognito, and add rate limiting.
- Enable Multi-AZ, backups and deletion protection on RDS.

## License

MIT
