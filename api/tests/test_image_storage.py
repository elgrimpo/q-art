from unittest.mock import MagicMock

import pytest
from botocore.exceptions import ClientError

from api.scripts.check_image_storage import FLAGS, check_controls, check_staging
from api.utils.image_storage import DEFAULT_BUCKETS, image_buckets


def test_bucket_selection():
    assert image_buckets({}) == DEFAULT_BUCKETS
    for pair in [("one", ""), ("one", "one"), ("one", DEFAULT_BUCKETS[1]), DEFAULT_BUCKETS[::-1]]:
        with pytest.raises(ValueError):
            image_buckets(dict(QART_ORIGINAL_BUCKET=pair[0], QART_PREVIEW_BUCKET=pair[1]))
    assert image_buckets(dict(QART_ORIGINAL_BUCKET="one", QART_PREVIEW_BUCKET="two")) == ("one", "two")
    storage = MagicMock()
    with pytest.raises(ValueError):
        check_staging(storage, MagicMock(), DEFAULT_BUCKETS)
    storage.put_object.assert_not_called()


def test_bucket_controls_fail_closed():
    storage = MagicMock()
    flags = dict.fromkeys(FLAGS, True)
    storage.get_public_access_block.return_value = {"PublicAccessBlockConfiguration": flags}
    policy = {"IsPublic": False}
    storage.get_bucket_policy_status.return_value = {"PolicyStatus": policy}
    grants = []
    storage.get_bucket_acl.return_value = {"Grants": grants}
    check_controls(storage, "test")
    for flag in FLAGS:
        flags[flag] = False
        with pytest.raises(RuntimeError):
            check_controls(storage, "test")
        flags[flag] = True
    policy["IsPublic"] = True
    with pytest.raises(RuntimeError):
        check_controls(storage, "test")
    policy["IsPublic"] = False
    grants.append({"Grantee": {"Type": "Group"}})
    with pytest.raises(RuntimeError):
        check_controls(storage, "test")


@pytest.mark.parametrize("result", ["AccessDenied", "NoSuchKey", "public"])
def test_staging_checks_all_layouts_and_cleans_up_on_failure(result):
    app, anonymous = MagicMock(), MagicMock()
    app.put_object.return_value = {"VersionId": "synthetic"}
    app.get_object.return_value["Body"].read.side_effect = lambda: app.put_object.call_args.kwargs["Body"]
    if result != "public":
        anonymous.get_object.side_effect = ClientError({
            "Error": {"Code": result}, "ResponseMetadata": {"HTTPStatusCode": 403},
        }, "GetObject")
    if result == "AccessDenied":
        check_staging(app, anonymous, ("originals", "previews"))
        original, hd, preview = [call.kwargs for call in anonymous.get_object.call_args_list]
        assert original["Key"] == preview["Key"]
        assert hd["Key"].startswith(f"hd/v1/{original['Key'][:-4]}/")
        assert original["Bucket"] == hd["Bucket"] == "originals"
        assert preview["Bucket"] == "previews"
    else:
        with pytest.raises(RuntimeError if result == "public" else ClientError):
            check_staging(app, anonymous, ("originals", "previews"))
    assert app.delete_object.call_count == app.put_object.call_count > 0
    for write, delete in zip(app.put_object.call_args_list, app.delete_object.call_args_list):
        assert delete.kwargs == {"Bucket": write.kwargs["Bucket"], "Key": write.kwargs["Key"],
                                 "VersionId": "synthetic"}
