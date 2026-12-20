import json
import os
import threading
from pathlib import Path
from typing import Any

try:
    import boto3
    from botocore.config import Config
except ImportError:
    boto3 = None
    Config = None

try:
    import psycopg
except ImportError:
    psycopg = None


class B2Storage:
    """Minimal S3-compatible storage for Backblaze B2."""

    def __init__(self):
        required = ["B2_S3_ENDPOINT", "B2_REGION", "B2_BUCKET", "B2_KEY_ID", "B2_APPLICATION_KEY"]
        missing = [k for k in required if not os.environ.get(k)]
        if missing:
            raise RuntimeError(f"Variabili B2 mancanti: {', '.join(missing)}")
        if boto3 is None:
            raise RuntimeError("boto3 non installato (pip install boto3)")
        self.bucket = os.environ["B2_BUCKET"]
        self.s3 = boto3.client(
            "s3",
            endpoint_url=os.environ["B2_S3_ENDPOINT"],
            region_name=os.environ["B2_REGION"],
            aws_access_key_id=os.environ["B2_KEY_ID"],
            aws_secret_access_key=os.environ["B2_APPLICATION_KEY"],
            config=Config(
                s3={"addressing_style": "path"},
                retries={"max_attempts": 3, "mode": "standard"},
                signature_version="s3v4",
                request_checksum_calculation="when_required",
                response_checksum_validation="when_required",
            ),
        )

    def put(self, path: str, data: bytes, content_type: str = "application/octet-stream") -> None:
        self.s3.put_object(Bucket=self.bucket, Key=path, Body=data, ContentType=content_type)

    def get(self, path: str) -> bytes | None:
        try:
            r = self.s3.get_object(Bucket=self.bucket, Key=path)
            return r["Body"].read()
        except self.s3.exceptions.NoSuchKey:
            return None
        except Exception as e:
            code = getattr(e, "response", {}).get("Error", {}).get("Code")
            if code in ("NoSuchKey", "404", "NotFound"):
                return None
            raise

    def delete(self, path: str) -> None:
        self.s3.delete_object(Bucket=self.bucket, Key=path)

    def list(self, prefix: str) -> list[dict]:
        out = []
        token = None
        while True:
            args = dict(Bucket=self.bucket, Prefix=prefix)
            if token:
                args["ContinuationToken"] = token
            r = self.s3.list_objects_v2(**args)
            for o in r.get("Contents", []):
                out.append({"key": o["Key"], "size": o.get("Size", 0)})
            if not r.get("IsTruncated"):
                break
            token = r.get("NextContinuationToken")
        return out


class PostgresKV:
    """Two-row KV table in Neon/Postgres for index and requests JSON."""

    def __init__(self):
        url = os.environ.get("DATABASE_URL") or os.environ.get("NEON_DATABASE_URL")
        if not url:
            raise RuntimeError("Variabile DATABASE_URL/NEON_DATABASE_URL mancante")
        if psycopg is None:
            raise RuntimeError("psycopg non installato (pip install 'psycopg[binary]')")
        self.url = url
        self._lock = threading.RLock()
        self._init()

    def _conn(self):
        url = self.url
        if url.startswith("postgresql://"):
            url = "postgresql://" + url[len("postgresql://"):]
        return psycopg.connect(url, connect_timeout=10, autocommit=True)

    def _init(self):
        with self._conn() as conn, conn.cursor() as cur:
            cur.execute("""
                CREATE TABLE IF NOT EXISTS filesmcp_kv (
                    k TEXT PRIMARY KEY,
                    v JSONB NOT NULL,
                    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
                )
            """)

    def get(self, key: str, default: Any) -> Any:
        with self._lock, self._conn() as conn, conn.cursor() as cur:
            cur.execute("SELECT v FROM filesmcp_kv WHERE k = %s", (key,))
            row = cur.fetchone()
            return row[0] if row else default

    def set(self, key: str, value: Any) -> None:
        with self._lock, self._conn() as conn, conn.cursor() as cur:
            cur.execute("""
                INSERT INTO filesmcp_kv(k, v) VALUES (%s, %s::jsonb)
                ON CONFLICT (k) DO UPDATE SET v = EXCLUDED.v, updated_at = now()
            """, (key, json.dumps(value, ensure_ascii=False)))


def cloud_backend() -> tuple[bool, Any | None, Any | None]:
    """Return (enabled, storage, kv)."""
    if os.environ.get("B2_S3_ENDPOINT") or os.environ.get("DATABASE_URL") or os.environ.get("NEON_DATABASE_URL"):
        storage = B2Storage()
        kv = PostgresKV()
        return True, storage, kv
    return False, None, None
