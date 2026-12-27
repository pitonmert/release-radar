"""APNs delivery. A temporary failure leaves only that device's job pending."""

import os
from pathlib import Path
import time

import httpx
import jwt


class Push:
    def __init__(self):
        self.team = os.environ["APPLE_TEAM_ID"]
        self.bundle = os.environ["APPLE_BUNDLE_ID"]
        self.key_id = os.environ["APNS_KEY_ID"]
        self.key = Path(os.environ["APNS_KEY_PATH"]).read_text()
        self.client = httpx.Client(http2=True, timeout=10)
        self.issued = 0
        self.host = ("api.sandbox.push.apple.com" if os.getenv("APP_ATTEST_ENV") == "development"
                     else "api.push.apple.com")

    def send(self, token, rid, source, title, preview):
        now = int(time.time())
        if now - self.issued >= 3000:
            self.auth = jwt.encode({"iss": self.team, "iat": now}, self.key, algorithm="ES256",
                                   headers={"kid": self.key_id})
            self.issued = now
        try:
            response = self.client.post(
                f"https://{self.host}/3/device/{token}",
                headers={"authorization": "bearer " + self.auth, "apns-topic": self.bundle,
                         "apns-push-type": "alert", "apns-collapse-id": rid,
                         "apns-expiration": str(now + 86400)},
                json={"aps": {"alert": {"title": source, "subtitle": title[:160], "body": preview},
                              "sound": "default"}, "releaseId": rid},
            )
        except httpx.HTTPError:
            return "pending"
        if response.status_code == 200:
            return "sent"
        if response.status_code == 410 or (
            response.status_code == 400 and response.json().get("reason") == "BadDeviceToken"
        ):
            return "invalid"
        return "pending"
