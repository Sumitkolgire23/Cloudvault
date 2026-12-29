import os
import re
import secrets
import uuid
from contextlib import asynccontextmanager

import boto3
import psycopg
from botocore.config import Config
from fastapi import Depends, FastAPI, Header, HTTPException
from pydantic import BaseModel, Field


def connect():
    return psycopg.connect(
        host=os.environ["DB_HOST"], port=os.environ["DB_PORT"],
        dbname=os.environ["DB_NAME"], user=os.environ["DB_USER"],
        password=os.environ["DB_PASSWORD"], sslmode="require",
    )


@asynccontextmanager
async def lifespan(_: FastAPI):
    with connect() as db:
        db.execute(
            "CREATE TABLE IF NOT EXISTS files ("
            "id UUID PRIMARY KEY, name TEXT NOT NULL, "
            "created_at TIMESTAMPTZ NOT NULL DEFAULT now())"
        )
    yield


app = FastAPI(title="CloudVault API", lifespan=lifespan)


def require_key(x_api_key: str = Header(default="")):
    if not secrets.compare_digest(x_api_key.encode(), os.environ["API_KEY"].encode()):
        raise HTTPException(401, "Invalid API key")


class NewFile(BaseModel):
    name: str = Field(min_length=1, max_length=200)


@app.get("/health")
def health():
    return {"status": "ok"}


@app.post("/files", status_code=201, dependencies=[Depends(require_key)])
def create_file(body: NewFile):
    file_id = uuid.uuid4()
    name = re.sub(r"[^A-Za-z0-9._-]", "_", body.name)
    with connect() as db:
        db.execute("INSERT INTO files (id, name) VALUES (%s, %s)", (file_id, name))
    region = os.environ["AWS_REGION"]
    s3 = boto3.client(
        "s3", region_name=region,
        endpoint_url=f"https://s3.{region}.amazonaws.com",
        config=Config(signature_version="s3v4", s3={"addressing_style": "virtual"}),
    )
    url = s3.generate_presigned_url(
        "put_object",
        Params={"Bucket": os.environ["BUCKET"], "Key": f"uploads/{file_id}/{name}"},
        ExpiresIn=900,
    )
    return {"id": str(file_id), "upload_url": url}


@app.get("/files/{file_id}", dependencies=[Depends(require_key)])
def get_file(file_id: uuid.UUID):
    with connect() as db:
        row = db.execute(
            "SELECT name, created_at FROM files WHERE id = %s", (file_id,)
        ).fetchone()
    if row is None:
        raise HTTPException(404, "File not found")
    table = boto3.resource("dynamodb").Table(os.environ["TABLE_NAME"])
    result = table.get_item(Key={"file_id": str(file_id)}).get("Item")
    return {
        "id": str(file_id), "name": row[0], "created_at": row[1],
        "status": "processed" if result else "pending", "result": result,
    }
