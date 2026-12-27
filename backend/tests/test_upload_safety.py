from __future__ import annotations

import hashlib
import io
import tempfile
import unittest
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.testclient import TestClient

from backend.app.core.request_limits import RequestBodyLimitMiddleware
from backend.app.services.upload_service import (
    EmptyUploadError,
    UploadTooLargeError,
    stream_upload_to_path,
)


class StreamingUploadTests(unittest.TestCase):
    def test_streams_in_chunks_and_returns_the_digest(self):
        payload = (b"deepguard-evidence-" * 190_000)[:2_500_000]
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "intake.bin"
            size, digest = stream_upload_to_path(
                io.BytesIO(payload), target, max_bytes=len(payload), chunk_size=4096
            )
            self.assertEqual(size, len(payload))
            self.assertEqual(digest, hashlib.sha256(payload).hexdigest())
            self.assertEqual(target.read_bytes(), payload)

    def test_over_limit_stream_is_removed(self):
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "intake.bin"
            with self.assertRaises(UploadTooLargeError):
                stream_upload_to_path(io.BytesIO(b"012345"), target, max_bytes=5)
            self.assertFalse(target.exists())

    def test_empty_stream_is_removed(self):
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "intake.bin"
            with self.assertRaises(EmptyUploadError):
                stream_upload_to_path(io.BytesIO(b""), target, max_bytes=5)
            self.assertFalse(target.exists())

    def test_request_middleware_rejects_body_before_route_processing(self):
        api = FastAPI()
        reached_route = {"value": False}

        @api.post("/upload")
        async def upload(request: Request):
            reached_route["value"] = True
            return {"size": len(await request.body())}

        limited_api = RequestBodyLimitMiddleware(
            api,
            limits={"/upload": 4},
            multipart_overhead=0,
        )
        with TestClient(limited_api) as client:
            response = client.post("/upload", content=b"12345")

        self.assertEqual(response.status_code, 413)
        self.assertFalse(reached_route["value"])


if __name__ == "__main__":
    unittest.main()
