"""Cloud Storage object operations: copy, generations, object versioning and generation preconditions.

A live object is a row of ``bucket["objects"]``. With versioning on, the version it replaces (or a deleted one) moves
to ``bucket["noncurrent"]``, so everything that reads ``objects`` sees live ones only.
"""
from __future__ import annotations

PRECONDITION = "HTTPError 412: At least one of the pre-conditions you specified did not hold."
_UNMATCHED = "The following URLs matched no objects or files:\n-{}"


def _bucket(state: dict, name: str) -> dict | None:
    return next((b for b in state.get("buckets") or [] if b.get("name") == name), None)


def split(url: str) -> tuple[str, str, int | None]:
    """gs://bucket/object#generation -> (bucket, object, generation)."""
    bucket, _, key = url[len("gs://"):].partition("/")
    key, _, gen = key.partition("#")
    return bucket, key, int(gen) if gen.isdigit() else None


def generation(state: dict, obj: dict) -> int:
    if not obj.get("generation"):
        state["gcs_generation"] = state.get("gcs_generation", 1700000000000000) + 1
        obj["generation"] = state["gcs_generation"]
    return obj["generation"]


def _retire(state: dict, bucket: dict, obj: dict) -> None:
    bucket["objects"].remove(obj)
    if bucket.get("versioning"):
        generation(state, obj)
        bucket.setdefault("noncurrent", []).append(obj)


def copy(state: dict, payload: dict) -> dict:
    source, dest = str(payload.get("source") or ""), str(payload.get("destination") or "")
    for url in (source, dest):
        if not url.startswith("gs://"):
            return {"ok": False, "error": _UNMATCHED.format(url) + "\n(The Cloud Shell here has no local files: copy "
                    "between gs:// URLs.)"}
    sb, sk, sgen = split(source)
    db, dk, _ = split(dest)
    src_bucket, dst_bucket = _bucket(state, sb), _bucket(state, db)
    if src_bucket is None or dst_bucket is None:
        return {"ok": False, "error": f"HTTPError 404: The specified bucket does not exist: gs://{sb if src_bucket is None else db}"}
    pool = (src_bucket.get("objects") or []) + ((src_bucket.get("noncurrent") or []) if sgen else [])
    obj = next((o for o in pool if o.get("name") == sk and (sgen is None or generation(state, o) == sgen)), None)
    if obj is None:
        return {"ok": False, "error": _UNMATCHED.format(source)}
    if not dk or dest.endswith("/"):
        dk = (dk.rstrip("/") + "/" if dk else "") + sk.rsplit("/", 1)[-1]
    live = next((o for o in dst_bucket.setdefault("objects", []) if o.get("name") == dk), None)
    expected = payload.get("if_generation_match")
    if expected not in (None, ""):
        current = generation(state, live) if live else 0
        if str(current) != str(expected):
            return {"ok": False, "error": PRECONDITION}
    new = {k: v for k, v in obj.items() if k != "generation"}
    new["name"] = dk
    generation(state, new)
    if live is not None:
        _retire(state, dst_bucket, live)
    dst_bucket["objects"].append(new)
    return {"ok": True, "message": f"Copying {source} to gs://{db}/{dk}\n  Completed files 1/1"}


def delete(state: dict, payload: dict) -> dict:
    """Remove an object: the live one (kept as noncurrent when versioned), one generation, or every version."""
    bucket = _bucket(state, str(payload.get("bucket") or ""))
    name, gen = str(payload.get("name") or ""), payload.get("generation")
    live = next((o for o in (bucket or {}).get("objects") or [] if o.get("name") == name), None)
    old = [o for o in (bucket or {}).get("noncurrent") or [] if o.get("name") == name]
    expected = payload.get("if_generation_match")
    if expected not in (None, "") and str(generation(state, live) if live else 0) != str(expected):
        return {"ok": False, "error": PRECONDITION}
    if gen:
        hit = next((o for o in ([live] if live else []) + old if generation(state, o) == int(gen)), None)
        if hit is None:
            return {"ok": False, "error": _UNMATCHED.format(f"gs://{payload.get('bucket')}/{name}#{gen}")}
        bucket["objects" if hit is live else "noncurrent"].remove(hit)
    elif payload.get("all_versions") and (live or old):
        if live:
            bucket["objects"].remove(live)
        bucket["noncurrent"] = [o for o in bucket.get("noncurrent") or [] if o.get("name") != name]
    elif live:
        _retire(state, bucket, live)
    else:
        return {"ok": False, "error": _UNMATCHED.format(f"gs://{payload.get('bucket')}/{name}")}
    return {"ok": True, "message": f"Removing gs://{bucket['name']}/{name}..."}


def listing(state: dict, bucket: dict, all_versions: bool) -> str:
    name = bucket["name"]
    if not all_versions:
        return "\n".join(f"gs://{name}/{o['name']}" for o in bucket.get("objects") or [])
    rows = (bucket.get("noncurrent") or []) + (bucket.get("objects") or [])
    rows = sorted(rows, key=lambda o: (o["name"], generation(state, o)))
    return "\n".join(f"gs://{name}/{o['name']}#{generation(state, o)}" for o in rows)
