"""Application-owned S3 paths for original and paid image variants."""


def hd_object_key(image_id, task_id):
    return f"hd/v1/{image_id}/{task_id}.png"


DEFAULT_BUCKETS = ("qrartimages", "qrartimageswatermarked")


def image_buckets(env):
    """Configure both variants together, so a partial staging setup fails closed."""
    original = env.get("QART_ORIGINAL_BUCKET")
    preview = env.get("QART_PREVIEW_BUCKET")
    if original is None and preview is None:
        return DEFAULT_BUCKETS
    if not original or not preview or original == preview:
        raise ValueError("Configure distinct original and preview buckets together")
    pair = (original, preview)
    if pair != DEFAULT_BUCKETS and set(pair).intersection(DEFAULT_BUCKETS):
        raise ValueError("Do not mix staging and production image buckets")
    return pair
