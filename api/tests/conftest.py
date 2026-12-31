import os
import pytest

# Must be set before any module-level code in the controllers runs,
# since those modules read env vars at import time.
os.environ.setdefault("MONGO_URL", "mongodb://localhost:27017")
os.environ.setdefault("SESSION_SECRET_KEY", "test-session-secret")
os.environ.setdefault("S3_URL", "https://test.s3.amazonaws.com")
os.environ.setdefault("AWS_ACCESS_KEY_ID", "test-access-key-id")
os.environ.setdefault("AWS_SECRET_ACCESS_KEY", "test-secret-key")
os.environ.setdefault("STRIPE_SECRET_KEY", "sk_test_placeholder")
os.environ.setdefault("STRIPE_WEBHOOK_SECRET", "whsec_placeholder")
os.environ.setdefault("STRIPE_API_KEY", "sk_test_placeholder")
os.environ.setdefault("STRIPE_ENDPOINT_SECRET", "whsec_placeholder")
os.environ.setdefault("FRONTEND_URL", "http://localhost:3000")
os.environ.setdefault("NEXTAUTH_SECRET", "test-nextauth-secret")
os.environ.setdefault("NEXTAUTH_URL", "http://localhost:3000")
os.environ.setdefault("BACKEND_JWT_SECRET", "test-backend-secret")
os.environ.setdefault("STRIPE_UNLOCK_PRICE_ID", "price_test_unlock_placeholder")
os.environ.setdefault("RESEND_API_KEY", "re_test_placeholder")
os.environ.setdefault("EMAIL_FROM", "Q-Art <login@test.local>")


@pytest.fixture
async def local_runware_db(monkeypatch, tmp_path):
    import asyncio
    import shutil
    import socket
    import subprocess

    from motor.motor_asyncio import AsyncIOMotorClient
    from pymongo.errors import ServerSelectionTimeoutError

    from api.controllers import runware_jobs

    executable = shutil.which("mongod")
    if not executable:
        pytest.skip("mongod is required for the local Runware recovery tests")
    folder = tmp_path / "mongo"
    folder.mkdir()
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    process = subprocess.Popen(
        [executable, "--dbpath", str(folder), "--port", str(port), "--bind_ip", "127.0.0.1",
         "--nounixsocket", "--logpath", str(folder / "mongod.log")],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    client = AsyncIOMotorClient(
        f"mongodb://127.0.0.1:{port}/?directConnection=true",
        serverSelectionTimeoutMS=700,
    )
    try:
        async with asyncio.timeout(8):
            while True:
                if process.poll() is not None:
                    pytest.fail("Temporary MongoDB exited before taking connections")
                try:
                    await client.admin.command("ping")
                    break
                except ServerSelectionTimeoutError:
                    await asyncio.sleep(0.1)
        database = client.get_database("runware_recovery_tests")
        monkeypatch.setattr(runware_jobs, "jobs", database.generation_jobs)
        monkeypatch.setattr(runware_jobs, "images", database.images)
        yield database
    finally:
        client.close()
        if process.poll() is None:
            process.terminate()
        await asyncio.to_thread(process.wait, 8)
