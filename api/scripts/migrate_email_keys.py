"""Offline, rerunnable migration. Pause all account writes before using --apply."""
import argparse
import asyncio
import os
import sys

from motor.motor_asyncio import AsyncIOMotorClient

from api.utils.identity import EMAIL_INDEX, email_key


async def migrate(users, apply=False):
    seen = set()
    changes = []
    invalid = duplicates = conflicts = 0
    async for row in users.find({}, {"email": 1, "email_key": 1}):
        email = row.get("email")
        if not isinstance(email, str) or not email.strip() or "@" not in email:
            invalid += 1
            continue
        key = email_key(email)
        if key in seen:
            duplicates += 1
        seen.add(key)
        if "email_key" not in row:
            changes.append((row["_id"], email, key))
        elif row["email_key"] != key:
            conflicts += 1

    print(f"Missing keys {len(changes)}, invalid accounts {invalid}, "
          f"duplicate keys {duplicates}, inconsistent keys {conflicts}")
    if invalid or duplicates or conflicts:
        raise ValueError("Resolve ambiguous accounts before continuing")
    if apply:
        for user_id, email, key in changes:
            result = await users.update_one(
                {"_id": user_id, "email": email, "email_key": {"$exists": False}},
                {"$set": {"email_key": key}},
            )
            if not result.matched_count:
                raise RuntimeError("Account changed during migration")
        if await users.find_one({"email_key": {"$exists": False}}, {"_id": 1}):
            raise RuntimeError("Unexpected account during migration")
        await users.create_index("email_key", name=EMAIL_INDEX, unique=True)
    return len(changes)


async def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    client = AsyncIOMotorClient(os.environ["MONGO_URL"])
    try:
        await migrate(client.QART.users, args.apply)
    finally:
        client.close()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except Exception as exc:
        print(f"Account migration stopped ({type(exc).__name__})", file=sys.stderr)
        sys.exit(1)
