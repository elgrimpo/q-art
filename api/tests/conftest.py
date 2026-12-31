import os

import dotenv
import pytest

# Controllers read configuration on import. Never inherit developer credentials,
# load a local .env, or point a module-level client at a real application DB.
_inherited_target = any(os.getenv(key) for key in (
    "MONGO_URL", "QART_ORIGINAL_BUCKET", "QART_PREVIEW_BUCKET", "AWS_ENDPOINT_URL",
))
dotenv.load_dotenv = lambda *args, **kwargs: False
for key in (
    "RUNWARE_KEY", "RUNWARE_API_KEY", "FAL_KEY", "QART_PREVIEWS_PAUSED", "QART_HD_PROVIDER",
    "AWS_PROFILE", "AWS_SESSION_TOKEN", "AWS_ENDPOINT_URL", "AWS_ENDPOINT_URL_S3",
    "AMPLITUDE_API_KEY", "NEXT_PUBLIC_AMPLITUDE_API_KEY", "ADMIN_EMAILS",
):
    os.environ.pop(key, None)
os.environ.update({
    "QART_ORIGINAL_BUCKET": "test-originals",
    "QART_PREVIEW_BUCKET": "test-previews",
    "AWS_EC2_METADATA_DISABLED": "true",
    "MONGO_URL": "mongodb://localhost:1/?serverSelectionTimeoutMS=250",
    "SESSION_SECRET_KEY": "test-session-secret",
    "S3_URL": "https://test.s3.amazonaws.com",
    "AWS_ACCESS_KEY_ID": "test-access-key-id",
    "AWS_SECRET_ACCESS_KEY": "test-secret-key",
    "STRIPE_SECRET_KEY": "sk_test_placeholder",
    "STRIPE_WEBHOOK_SECRET": "whsec_placeholder",
    "STRIPE_API_KEY": "sk_test_placeholder",
    "STRIPE_ENDPOINT_SECRET": "whsec_placeholder",
    "FRONTEND_URL": "http://localhost:3000",
    "NEXTAUTH_SECRET": "test-nextauth-secret",
    "NEXTAUTH_URL": "http://localhost:3000",
    "BACKEND_JWT_SECRET": "test-backend-secret",
    "STRIPE_UNLOCK_PRICE_ID": "price_test_unlock_placeholder",
    "RESEND_API_KEY": "re_test_placeholder",
    "EMAIL_FROM": "Q-Art <login@test.local>",
})


def pytest_addoption(parser):
    parser.addoption("--run-paid-generation", action="store_true",
                     help="Allow the single billed Runware smoke test with disposable storage")


def pytest_configure(config):
    if config.getoption("--run-paid-generation"):
        if os.environ.get("CI") or _inherited_target or os.getenv("QART_TEST_MONGO_PORT"):
            raise pytest.UsageError("Paid generation requires a clean local test environment")
        if not os.getenv("QART_TEST_RUNWARE_KEY", "").strip():
            raise pytest.UsageError("Paid generation requires QART_TEST_RUNWARE_KEY")


def pytest_ignore_collect(collection_path, config):
    if collection_path.name == "test_e2e_generate.py" and not config.getoption("--run-paid-generation"):
        return True


def pytest_pycollect_makemodule(module_path, parent):
    # Explicit file selection bypasses pytest_ignore_collect.
    if module_path.name == "test_e2e_generate.py" and not parent.config.getoption("--run-paid-generation"):
        raise pytest.UsageError("Paid generation requires --run-paid-generation")


@pytest.fixture
async def isolated_db(tmp_path):
    import asyncio
    import shutil
    import socket
    import subprocess

    from motor.motor_asyncio import AsyncIOMotorClient
    from pymongo.errors import ServerSelectionTimeoutError

    # GitHub Actions provides a Mongo service, but no mongod executable.
    if os.environ.get("QART_TEST_MONGO_PORT"):
        from uuid import uuid4

        port = int(os.environ["QART_TEST_MONGO_PORT"])
        client = AsyncIOMotorClient(f"mongodb://127.0.0.1:{port}/?directConnection=true",
                                    serverSelectionTimeoutMS=3000)
        database = client.get_database("qart_test_" + uuid4().hex)
        try:
            await client.admin.command("ping")
            yield database
        finally:
            try:
                await client.drop_database(database.name)
            finally:
                client.close()
        return

    executable = shutil.which("mongod")
    if not executable:
        pytest.fail("Install mongod or configure a disposable local service with QART_TEST_MONGO_PORT")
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
        yield client.get_database("qart_tests")
    finally:
        client.close()
        if process.poll() is None:
            process.terminate()
        await asyncio.to_thread(process.wait, 8)


@pytest.fixture
async def local_runware_db(monkeypatch, isolated_db):
    from api.controllers import runware_jobs

    monkeypatch.setattr(runware_jobs, "jobs", isolated_db.generation_jobs)
    monkeypatch.setattr(runware_jobs, "images", isolated_db.images)
    return isolated_db
