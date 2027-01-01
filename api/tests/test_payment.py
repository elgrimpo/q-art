"""MongoDB concurrency and failure tests. Stripe, image storage and HD are local fakes."""
import asyncio
from copy import deepcopy
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock
from urllib.parse import parse_qs

from bson import ObjectId
from botocore.exceptions import ClientError
from fastapi import HTTPException
from pymongo.errors import AutoReconnect
import pytest
import stripe

from api.controllers import images_controller as gallery
from api.controllers import payment_controller as payments
from api.controllers import unlock_controller as unlock
from api.controllers import checkout_sessions as checkout_api
from api.utils.image_storage import hd_object_key

OWNER = "guest_creator"
ID = ObjectId()
IMAGE = str(ID)
SESSION = "cs_test_1"
URL = "https://checkout.stripe.test/session/"


def session_data(**overrides):
    return {
        "id": SESSION, "object": "checkout.session", "mode": "payment",
        "status": "complete", "payment_status": "paid", "amount_total": 399,
        "currency": "usd", "metadata": {"image_id": IMAGE}, "client_reference_id": OWNER,
        "payment_intent": "pi_fixture", **overrides,
    }


async def deliver(session, kind="completed"):
    event = {"id": "evt_fixture", "type": "checkout.session." + kind,
             "data": {"object": deepcopy(session)}}
    payments.stripe_client.construct_event.return_value.to_dict.return_value = event
    return await payments.stripe_webhook(AsyncMock(), "signed")


async def checkout():
    return await payments.create_unlock_checkout_session(IMAGE, OWNER)


@pytest.fixture
async def shop(monkeypatch, isolated_db):
    images = isolated_db.images
    await images.insert_one({
        "_id": ID, "user_id": OWNER, "unlocked": False,
        "image_url": "private", "watermarked_image_url": "preview", "prompt": "private",
    })
    monkeypatch.setenv("RUNWARE_KEY", "test-runware-key")
    monkeypatch.setattr(payments, "_images", images)
    monkeypatch.setattr(gallery, "db", isolated_db)
    monkeypatch.setattr(gallery, "images", images)
    monkeypatch.setattr(unlock, "images", images)
    runware = Mock(upscale=AsyncMock(return_value=(b"fixture", 0.0006)), close=AsyncMock())
    monkeypatch.setattr(unlock, "RunwareHD", Mock(return_value=runware))
    monkeypatch.setattr(payments, "require_checkout_original", AsyncMock())
    monkeypatch.setattr(payments.stripe_client, "construct_event", Mock())
    storage = AsyncMock()
    storage.__aenter__.return_value = storage
    objects = {}
    original = AsyncMock()
    original.__aenter__.return_value = original
    original.read.return_value = b"original"
    storage.get_object.return_value = {"Body": original}

    async def put_object(*, Bucket, Key, Body, Metadata, **kwargs):
        objects[Bucket, Key] = {"ContentLength": len(Body), "Metadata": Metadata}

    async def head_object(*, Bucket, Key):
        if (Bucket, Key) not in objects:
            raise ClientError({"Error": {"Code": "404"}}, "HeadObject")
        return objects[Bucket, Key]

    storage.put_object.side_effect = put_object
    storage.head_object.side_effect = head_object
    s3 = Mock(client=Mock(return_value=storage))
    monkeypatch.setattr(gallery, "s3_session", s3)
    monkeypatch.setattr(unlock, "s3_session", s3)
    by_key, sessions = {}, {}

    def create(params, options):
        key = options["idempotency_key"]
        if key not in by_key:
            sid = f"cs_test_{len(by_key) + 1}"
            by_key[key] = (deepcopy(params), sid)
            sessions[sid] = session_data(
                id=sid, url=URL + sid, status="open", payment_status="unpaid",
                metadata=params["metadata"], client_reference_id=params["client_reference_id"],
            )
        original, sid = by_key[key]
        assert params == original
        return SimpleNamespace(id=sid)

    def retrieve(sid):
        return stripe.checkout.Session.construct_from(deepcopy(sessions[sid]), "test")

    monkeypatch.setattr(checkout_api.sessions, "create", Mock(side_effect=create))
    monkeypatch.setattr(checkout_api.sessions, "retrieve", Mock(side_effect=retrieve))
    return SimpleNamespace(images=images, ledger=isolated_db.unlock_orders,
                           sessions=sessions, storage=storage, runware=runware, create=create)


async def test_simultaneous_checkout_and_cancel_resume_only_one_session(shop):
    results = await asyncio.gather(*(checkout() for _ in range(12)), return_exceptions=True)
    assert {"session_url": URL + SESSION} in results
    assert all(r == {"session_url": URL + SESSION} or
               (isinstance(r, HTTPException) and r.status_code == 409) for r in results)
    assert await checkout() == {"session_url": URL + SESSION}
    checkout_api.sessions.create.assert_called_once()
    call = checkout_api.sessions.create.call_args
    params = call.args[0]
    assert params["client_reference_id"] == OWNER
    assert params["metadata"]["image_id"] == IMAGE
    assert IMAGE in params["success_url"] and "{CHECKOUT_SESSION_ID}" in params["success_url"]
    assert "canceled=true" in params["cancel_url"]
    assert "payment_method_types" not in params
    attempt = (await shop.images.find_one({}))["checkout"]
    assert attempt["session_id"] == SESSION
    assert attempt["id"] == call.kwargs["options"]["idempotency_key"]
    assert "url" not in attempt
    assert "checkout" not in gallery.owner_image(await shop.images.find_one({}))


async def test_lost_response_replays_identical_parameters_after_config_change(shop, monkeypatch):
    def lost(*args, **kwargs):
        shop.create(*args, **kwargs)
        raise TimeoutError()

    checkout_api.sessions.create.side_effect = lost
    with pytest.raises(HTTPException) as exc:
        await checkout()
    assert exc.value.status_code == 502
    monkeypatch.setattr(checkout_api, "unlock_price_id", "other-price")
    monkeypatch.setattr(checkout_api, "frontend_url", "https://other.test")
    checkout_api.sessions.create.side_effect = shop.create
    assert await checkout() == {"session_url": URL + SESSION}
    first, retry = checkout_api.sessions.create.call_args_list
    assert first == retry
    assert list(shop.sessions) == [SESSION]


async def test_interrupted_save_uses_original_key_after_lease(shop, monkeypatch):
    update = shop.images.update_one

    async def interrupted(query, changes, **kwargs):
        if "checkout.session_id" in changes.get("$set", {}):
            raise AutoReconnect()
        return await update(query, changes, **kwargs)

    with monkeypatch.context() as outage:
        outage.setattr(shop.images, "update_one", interrupted)
        with pytest.raises(AutoReconnect):
            await checkout()
    with pytest.raises(HTTPException, match="CheckoutInProgress"):
        await checkout()
    await shop.images.update_one({}, {"$set": {"checkout.lease_until": 0}})
    assert await checkout() == {"session_url": URL + SESSION}
    assert len(shop.sessions) == 1


async def test_only_confirmed_expiry_releases_session_and_stale_event_cannot_clear_new(shop):
    await checkout()
    await shop.images.update_one({}, {"$set": {"checkout.expires_at": 0}})
    assert await checkout() == {"session_url": URL + SESSION}
    shop.sessions[SESSION].update(status="expired", url=None)
    replacement = await checkout()
    assert replacement == {"session_url": URL + "cs_test_2"}
    await deliver(shop.sessions[SESSION], "expired")
    assert await checkout() == replacement
    assert len(shop.sessions) == 2


async def test_failed_async_payment_releases_only_matching_checkout(shop):
    await checkout()
    session = shop.sessions[SESSION]
    session.update(status="complete", url=None)
    await deliver(session)
    await deliver(session, "async_payment_failed")
    await deliver(session)  # stale completed event
    assert await checkout() == {"session_url": URL + "cs_test_2"}


async def test_delayed_payment_blocks_deletion_recheckout_and_survives_guest_transfer(shop):
    await checkout()
    session = shop.sessions[SESSION]
    for admin in (False, True):
        with pytest.raises(HTTPException) as exc:
            await gallery.delete_image(IMAGE, OWNER if not admin else "admin", is_admin=admin)
        assert exc.value.status_code == 409
    session.update(status="complete", url=None)
    await deliver(session)
    with pytest.raises(HTTPException, match="PaymentProcessing"):
        await checkout()
    with pytest.raises(HTTPException, match="PaymentProcessing"):
        await gallery.delete_image(IMAGE, OWNER)
    assert not await shop.ledger.find_one({})
    await shop.images.update_one({}, {"$set": {"user_id": "member"}})
    session.update(payment_status="paid")
    await deliver(session, "async_payment_succeeded")
    await deliver(session, "async_payment_failed")
    assert (await shop.images.find_one({}))["unlock_pending"]
    with pytest.raises(HTTPException, match="PaymentRecorded"):
        await payments.create_unlock_checkout_session(IMAGE, "member")
    with pytest.raises(HTTPException) as exc:
        await gallery.delete_image(IMAGE, "member")
    assert exc.value.status_code == 409
    shop.storage.delete_object.assert_not_called()
    result = await unlock.unlock_image(IMAGE, None, "member")
    assert result["unlocked"] and "paid_session_id" not in result
    assert (await shop.ledger.find_one({}))["status"] == "fulfilled"


async def test_paid_status_before_webhook_never_opens_second_checkout(shop):
    await checkout()
    session = shop.sessions[SESSION]
    session.update(status="complete", payment_status="paid", url=None)
    with pytest.raises(HTTPException, match="PaymentRecorded"):
        await checkout()
    assert len(shop.sessions) == 1
    assert (await shop.ledger.find_one({}))["status"] == "pending_hd"
    await deliver(session)
    await deliver(session, "async_payment_succeeded")
    assert await shop.ledger.count_documents({}) == 1


async def test_late_or_conflicting_payments_are_auditable_without_artwork(shop):
    await gallery.delete_image(IMAGE, OWNER)
    assert not await shop.images.find_one({})
    await asyncio.gather(*(deliver(session_data()) for _ in range(8)))
    assert await shop.ledger.count_documents({}) == 1
    order = await shop.ledger.find_one({"_id": SESSION})
    assert order["status"] == "review" and order["reason"] == "image_unavailable"
    assert order["amount_total"] == 399 and order["currency"] == "usd"
    assert not {"image_url", "prompt", "content", "metadata"} & order.keys()
    await deliver(session_data(id="cs_bad_image", metadata={}))
    assert await shop.ledger.find_one({"_id": "cs_bad_image", "status": "review"})


async def test_webhook_and_return_race_hd_failure_retry_and_deletion(shop):
    await checkout()
    session = shop.sessions[SESSION]
    session.update(status="complete", payment_status="paid")
    shop.runware.upscale.side_effect = RuntimeError("unavailable")
    results = await asyncio.gather(
        deliver(session), unlock.unlock_image(IMAGE, SESSION, OWNER), return_exceptions=True,
    )
    assert results[0] == {"status": "ok"}
    assert isinstance(results[1], HTTPException) and results[1].status_code == 503
    assert await shop.ledger.count_documents({}) == 1
    assert await shop.ledger.find_one({"_id": SESSION, "status": "pending_hd"})
    with pytest.raises(HTTPException):
        await gallery.delete_image(IMAGE, OWNER)
    shop.runware.upscale.side_effect = None
    assert (await unlock.unlock_image(IMAGE, None, OWNER))["unlocked"]
    with pytest.raises(HTTPException, match="PaymentRecorded"):
        await checkout()
    await deliver(session_data(id="cs_duplicate_payment"))
    assert await shop.ledger.find_one({"_id": "cs_duplicate_payment", "reason": "other_purchase"})
    published = await shop.images.find_one({"_id": ID})
    await gallery.delete_image(IMAGE, OWNER)
    assert hd_object_key(IMAGE, published["hd_task_id"]) in {
        call.kwargs["Key"] for call in shop.storage.delete_object.await_args_list
    }
    await deliver(session)
    assert await shop.ledger.find_one({"_id": SESSION, "status": "fulfilled"})
    assert not await shop.images.find_one({})


async def test_outages_before_and_after_ledger_insert_retry_safely(shop, monkeypatch):
    with monkeypatch.context() as outage:
        outage.setattr(type(shop.ledger), "find_one_and_update", AsyncMock(side_effect=AutoReconnect()))
        with pytest.raises(HTTPException) as error:
            await deliver(session_data())
        assert error.value.status_code == 503
    assert not await shop.ledger.find_one({})
    with monkeypatch.context() as outage:
        outage.setattr(shop.images, "find_one_and_update", AsyncMock(side_effect=AutoReconnect()))
        with pytest.raises(HTTPException) as error:
            await deliver(session_data())
        assert error.value.status_code == 503
    assert await shop.ledger.find_one({"status": "reconcile"})
    await deliver(session_data())
    assert await shop.ledger.count_documents({}) == 1
    assert await shop.ledger.find_one({"status": "pending_hd"})
    assert (await shop.images.find_one({}))["unlock_pending"]


async def test_deletion_wins_while_source_check_in_flight(shop):
    async def remove_before_reservation(_):
        await gallery.delete_image(IMAGE, OWNER)

    payments.require_checkout_original.side_effect = remove_before_reservation
    with pytest.raises(HTTPException):
        await checkout()
    checkout_api.sessions.create.assert_not_called()


async def test_legacy_payment_while_deleting_is_queued(shop):
    await shop.images.update_one({}, {"$set": {"deleting": True}})
    await deliver(session_data())
    assert await shop.ledger.find_one({"status": "review", "reason": "image_unavailable"})
    assert "unlock_pending" not in await shop.images.find_one({})


@pytest.mark.parametrize("failure, status", [
    ("missing", 404), ("wrong_owner", 403), ("missing_preview", 409), ("missing_original", 503),
    ("paused", 503), ("missing_runware_key", 503), ("legacy_pending", 409),
    ("deleting", 404), ("unlocked", 409),
])
async def test_checkout_rejects_before_stripe(shop, monkeypatch, failure, status):
    if failure == "missing":
        await shop.images.delete_many({})
    elif failure == "wrong_owner":
        await shop.images.update_one({}, {"$set": {"user_id": "other"}})
    elif failure == "missing_preview":
        await shop.images.update_one({}, {"$unset": {"watermarked_image_url": ""}})
    elif failure == "missing_original":
        payments.require_checkout_original.side_effect = HTTPException(503)
    elif failure == "paused":
        monkeypatch.setenv("QART_HD_PAUSED", "1")
    elif failure == "missing_runware_key":
        monkeypatch.delenv("RUNWARE_KEY")
    else:
        field = "unlock_pending" if failure == "legacy_pending" else failure
        await shop.images.update_one({}, {"$set": {field: True}})
    with pytest.raises(HTTPException) as exc:
        await checkout()
    assert exc.value.status_code == status
    checkout_api.sessions.create.assert_not_called()


async def test_webhook_invalid_signature_returns_400():
    request = AsyncMock()
    request.body.return_value = b'{}'
    with pytest.raises(HTTPException) as error:
        await payments.stripe_webhook(request, "invalid")
    assert error.value.status_code == 400


async def test_unknown_event_ignored(shop):
    await deliver(session_data(), "unrelated")
    assert not await shop.ledger.find_one({})


async def test_legacy_delayed_settlement_and_failure_replay(shop):
    unpaid = session_data(payment_status="unpaid")
    await deliver(unpaid)
    shop.sessions[SESSION] = unpaid
    with pytest.raises(HTTPException, match="PaymentProcessing"):
        await checkout()
    with pytest.raises(HTTPException, match="PaymentProcessing"):
        await gallery.delete_image(IMAGE, OWNER)
    await deliver(unpaid, "async_payment_failed")
    await deliver(unpaid)
    assert "checkout" not in await shop.images.find_one({})
    await deliver(dict(unpaid, id="cs_legacy_2"))
    await deliver(session_data(id="cs_legacy_2"), "async_payment_succeeded")
    assert await shop.ledger.find_one({"_id": "cs_legacy_2", "status": "pending_hd"})


async def test_wrong_reference_never_grants_unlock(shop):
    await deliver(session_data(client_reference_id="guest_other"))
    assert await shop.ledger.find_one({"status": "review", "reason": "checkout_mismatch"})
    assert "unlock_pending" not in await shop.images.find_one({})
    with pytest.raises(HTTPException) as error:
        await unlock.unlock_image(IMAGE, None, OWNER)
    assert error.value.status_code == 402


async def test_interrupted_binding_and_fulfillment_can_be_repaired_offline(shop, monkeypatch):
    from api.scripts.reconcile_unlock_orders import inspect_orders

    db = shop.images.database
    with monkeypatch.context() as outage:
        outage.setattr(shop.images, "find_one_and_update", AsyncMock(side_effect=AutoReconnect()))
        with pytest.raises(HTTPException):
            await deliver(session_data())
    assert await inspect_orders(db) == {"reconcile": 1}
    assert "unlock_pending" not in await shop.images.find_one({})
    assert await inspect_orders(db, apply=True) == {"pending_hd": 1}
    assert (await shop.images.find_one({}))["unlock_pending"]
    with monkeypatch.context() as outage:
        outage.setattr(unlock, "mark_fulfilled", AsyncMock(side_effect=AutoReconnect()))
        with pytest.raises(AutoReconnect):
            await unlock.unlock_image(IMAGE, None, OWNER)
    assert await inspect_orders(db, apply=True) == {"fulfilled": 1}
    assert await inspect_orders(db, apply=True) == {}
    shop.runware.upscale.assert_awaited_once()
    checkout_api.sessions.create.assert_not_called()
    checkout_api.sessions.retrieve.assert_not_called()


async def test_payment_wins_during_deletion_reservation(shop, monkeypatch):
    original = shop.images.find_one_and_update

    async def pay_before_delete(query, changes, **kwargs):
        if changes.get("$set", {}).get("deleting"):
            await deliver(session_data())
        return await original(query, changes, **kwargs)

    monkeypatch.setattr(shop.images, "find_one_and_update", pay_before_delete)
    with pytest.raises(HTTPException) as error:
        await gallery.delete_image(IMAGE, OWNER)
    assert error.value.status_code == 409
    shop.storage.delete_object.assert_not_awaited()
    assert (await shop.images.find_one({}))["unlock_pending"]


async def test_orphaned_creation_can_only_be_replaced_after_fixed_expiry(shop):
    checkout_api.sessions.create.side_effect = TimeoutError()
    with pytest.raises(HTTPException):
        await checkout()
    with pytest.raises(HTTPException, match="CheckoutInProgress"):
        await gallery.delete_image(IMAGE, OWNER)
    first = (await shop.images.find_one({}))["checkout"]["id"]
    await shop.images.update_one({}, {"$set": {"checkout.expires_at": 0}})
    checkout_api.sessions.create.side_effect = shop.create
    assert await checkout() == {"session_url": URL + SESSION}
    assert (await shop.images.find_one({}))["checkout"]["id"] != first


async def test_sdk_transmits_persisted_key_and_attempt(isolated_db, monkeypatch):
    # Exercise the SDK's real parameter encoding without opening a socket.
    response = '{"id":"cs_test_1","object":"checkout.session"}'
    transport = Mock(return_value=(response, 200, {}))
    monkeypatch.setattr(stripe.RequestsClient, "request", transport)
    image = {"_id": ID, "user_id": OWNER}
    await isolated_db.images.insert_one(image)
    await checkout_api.create_session(isolated_db.images, image, {"_id": ID})
    attempt = (await isolated_db.images.find_one({}))["checkout"]
    method, url, headers, body = transport.call_args.args
    assert method == "post" and url.endswith("/v1/checkout/sessions")
    assert headers["Idempotency-Key"] == attempt["id"]
    params = parse_qs(body)
    assert params["metadata[attempt_id]"] == [attempt["id"]]
    assert params["expires_at"] == [str(attempt["expires_at"])]
    assert attempt["session_id"] == SESSION


async def test_paid_subscription_cannot_fulfill_an_image(shop):
    await deliver(session_data(mode="subscription"))
    assert not await shop.ledger.find_one({})
    assert "unlock_pending" not in await shop.images.find_one({})


async def test_mismatched_paid_attempt_is_held_for_review(shop):
    await checkout()
    shop.sessions[SESSION].update(status="complete", payment_status="paid", client_reference_id="other")
    with pytest.raises(HTTPException, match="PaymentReview"):
        await checkout()
    assert await shop.ledger.find_one({"status": "review", "reason": "checkout_mismatch"})
    assert len(shop.sessions) == 1
    assert "unlock_pending" not in await shop.images.find_one({})


async def test_return_during_settlement_and_retry_after_webhook(shop):
    await checkout()
    session = shop.sessions[SESSION]
    session.update(status="complete", url=None)
    with pytest.raises(HTTPException, match="PaymentProcessing"):
        await unlock.unlock_image(IMAGE, SESSION, OWNER)
    shop.runware.upscale.assert_not_awaited()
    assert not await shop.ledger.find_one({})
    session.update(payment_status="paid")
    await deliver(session, "async_payment_succeeded")
    checkout_api.sessions.retrieve.side_effect = TimeoutError()
    assert (await unlock.unlock_image(IMAGE, SESSION, OWNER))["unlocked"]
    assert await shop.ledger.find_one({"_id": SESSION, "status": "fulfilled"})
