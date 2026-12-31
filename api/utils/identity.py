"""Shared account key for verified sign-ins and token resolution."""
from fastapi import HTTPException

EMAIL_INDEX = "unique_verified_email"


def email_key(email: str) -> str:
    return email.strip().lower()


async def ensure_email_index(users):
    """Only bootstrap empty databases. Existing accounts need a reviewed migration."""
    index = (await users.index_information()).get(EMAIL_INDEX)
    if index is None and await users.find_one({}, {"_id": 1}) is None:
        await users.create_index("email_key", name=EMAIL_INDEX, unique=True)
        return
    if index is None:
        # A concurrent first sign-in may have initialized the collection.
        index = (await users.index_information()).get(EMAIL_INDEX)
    if not (index and index.get("unique") and index["key"] == [("email_key", 1)]
            and not index.get("sparse") and not index.get("partialFilterExpression")):
        raise HTTPException(503, "Account migration required")
