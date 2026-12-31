"""Application-owned S3 paths for original and paid image variants."""


def hd_object_key(image_id, task_id):
    return f"hd/v1/{image_id}/{task_id}.png"
