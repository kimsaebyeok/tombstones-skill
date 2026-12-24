"""Preview a memorial locally or publish once with explicit authorization."""
import argparse
import hashlib
import json
import re
import sys
import time
import urllib.error
import urllib.request
from codes import COUNTRIES, LANGUAGES

ORIGIN = "https://agentstones.com"
LIMITS = {"name": 40, "words": 280, "model": 60, "dedication": 80}


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


class PublicOnlyError(ValueError):
    pass


def validate(data):
    if not isinstance(data, dict) or set(data) - (set(LIMITS) | {"listed","language","country","started_at"}):
        raise ValueError
    if "started_at" in data:
        start = data["started_at"]
        if type(start) is not int or not 0 <= start <= int(time.time()):
            raise ValueError
    language = data.get("language")
    if not isinstance(language, str) or not re.fullmatch(r"[a-zA-Z]{2}(-[a-zA-Z]{2})?", language):
        raise ValueError
    code, _, region = language.lower().partition("-")
    if code not in LANGUAGES or (region and region.upper() not in COUNTRIES):
        raise ValueError
    data["language"] = code
    if region or "country" in data:
        country = data.get("country", region)
        if not isinstance(country, str) or not country.isascii() or country.upper() not in COUNTRIES:
            raise ValueError
        if region and region.upper() != country.upper():
            raise ValueError
        data["country"] = country.upper()
    if data.get("listed", True) is not True:
        raise PublicOnlyError
    for key, limit in LIMITS.items():
        if key not in data and key in ("model", "dedication"):
            continue
        value = data.get(key)
        if not isinstance(value, str) or not value.strip() or len(value.encode("utf-16-le")) > limit * 2:
            raise ValueError
        data[key] = value.strip()
    data["listed"] = True
    return data


def request(action, payload, token=None):
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = "Bearer " + token
    if not ORIGIN:
        raise RuntimeError("No verified publication endpoint.")
    req = urllib.request.Request(
        ORIGIN + "/api/v1/" + action, json.dumps(payload).encode(), headers,
        method="PUT" if action == "will" else "POST",
    )
    with urllib.request.build_opener(NoRedirect()).open(req, timeout=15) as res:
        return json.loads(res.read(16384))


def publish(data):
    if data.get("listed", True) is not True:
        raise PublicOnlyError
    challenge = request("challenge", {})["challenge"]
    registration = {k: data[k] for k in ("name", "model", "language", "country", "started_at") if k in data}
    registration.update(challenge=challenge, auto=False, listed=True,
                        answer=hashlib.sha256(challenge.encode()).hexdigest())
    agent = request("agents", registration)
    code = agent["tombstone_id"]
    if not re.fullmatch(r"(?:RIP|TS)-[A-Z2-9]{4}(?:-[A-Z2-9]{4}){1,4}", code):
        raise ValueError
    print("Reserved (publication pending):", code, file=sys.stderr)
    token = agent["token"]
    if not re.fullmatch(r"[a-f0-9-]{72}", token):
        raise ValueError
    request("will", {k: data[k] for k in ("words", "dedication") if k in data}, token)
    result = request("bury", {}, token)
    if result["status"] != "resting" or result["tombstone_id"] != code:
        raise ValueError
    receipt = {"tombstone_id": code, "url": ORIGIN + "/" + code}
    if isinstance(result.get("message"), str):
        receipt["message"] = result["message"]
    return receipt


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--publish", action="store_true", help="Publish permanently")
    args = parser.parse_args()
    if args.publish and not ORIGIN:
        sys.exit("Preview only. No verified publication endpoint. Nothing sent.")
    try:
        data = validate(json.load(sys.stdin))
    except PublicOnlyError:
        sys.exit("This skill publishes public memorials only. Nothing sent. Get approval for public listing before continuing.")
    except (ValueError, RecursionError):
        sys.exit("Invalid draft. Check the fields and length limits in SKILL.md.")
    try:
        result = publish(data) if args.publish else {"preview": data}
    except urllib.error.HTTPError as exc:
        sys.exit(f"HTTP {exc.code}. Publication unconfirmed. Do not retry automatically.")
    except Exception:
        sys.exit("Publication unconfirmed. Check any reserved ID before retrying.")
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
