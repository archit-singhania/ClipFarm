"""Test native Keychain storage with a disposable, non-secret audit item."""
import json
from pathlib import Path
import sys
import uuid

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from framefold.social_providers import KeychainStore, ProviderError


def main():
    store = KeychainStore()
    store.service = "com.clipfarm.publisher.audit"
    reference = "local-verification-" + uuid.uuid4().hex
    value = {"purpose": "non-secret-local-verification"}
    saved = False
    result = {"real_account_credentials_accessed": False}
    try:
        store.set(reference, value)
        saved = True
        result["set"] = True
        result["read"] = store.get(reference) == value
        store.delete(reference)
        saved = False
        result["delete"] = True
        try:
            store.get(reference)
            result["missing_after_delete"] = False
        except ProviderError as error:
            result["missing_after_delete"] = error.category == "auth"
        result["passed"] = all(result[key] for key in ("set", "read", "delete", "missing_after_delete"))
    except Exception as error:
        result.update(passed=False, error=str(error))
    finally:
        if saved:
            try:
                store.delete(reference)
                result["cleanup"] = True
            except Exception:
                result.update(cleanup=False, test_item_reference=reference)
        print(json.dumps(result))
    return not result.get("passed", False)


if __name__ == "__main__":
    raise SystemExit(main())
