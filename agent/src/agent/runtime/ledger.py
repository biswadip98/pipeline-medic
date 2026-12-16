"""The model call cap, kept in S3 (D57, D59).

Same numbers and rules as the local ledger (D29). A call is written before it is sent;
two runs cannot both take the last call because every write says "only if the object
is still the one I read" (If-Match; If-None-Match on the first write).
"""

import json
import random
import time
from datetime import timedelta
from typing import Any

from agent.budget import BudgetExceeded, CallLedger

DEFAULT_KEY = "ledger/model-calls.jsonl"
TRIES = 8
# Matches the bucket's 7 day expiry; older entries no longer count for anything
KEEP_DAYS = 7
# 412: the object changed; 409: another write on the same object is in progress
CONFLICTS = {"PreconditionFailed", "ConditionalRequestConflict"}


class S3CallLedger(CallLedger):
    def __init__(self, client: Any, bucket: str, key: str = DEFAULT_KEY, **kw: Any):
        super().__init__(**kw)
        self.client, self.bucket, self.key = client, bucket, key

    def reserve(self, incident: str) -> None:
        from botocore.exceptions import BotoCoreError, ClientError

        try:
            for _ in range(TRIES):
                etag, text = self._read()
                today, mine = self._counts(text, incident)
                self._check(today, mine)
                if self._write(text, etag, incident):
                    return
                time.sleep(random.uniform(0.02, 0.15))
        except (ClientError, BotoCoreError):
            raise BudgetExceeded("model call log cannot be used") from None
        raise BudgetExceeded("model call log is busy")

    def _read(self) -> tuple[str | None, str]:
        from botocore.exceptions import ClientError

        try:
            found = self.client.get_object(Bucket=self.bucket, Key=self.key)
        except ClientError as error:
            code = error.response.get("Error", {}).get("Code")
            # Without s3:ListBucket (the role has none: least privilege) S3 answers a
            # missing key with AccessDenied, not NoSuchKey. Treating both as "no ledger
            # yet" is safe: the first write is If-None-Match, so it cannot replace an
            # existing ledger, and a role with no write access fails there
            if code in ("NoSuchKey", "404", "AccessDenied", "403"):
                return None, ""
            raise
        return found["ETag"], found["Body"].read().decode("utf-8")

    def _write(self, text: str, etag: str | None, incident: str) -> bool:
        from botocore.exceptions import ClientError

        now = self.now()
        cutoff = (now - timedelta(days=KEEP_DAYS)).date().isoformat()
        kept = [ln for ln in text.splitlines() if json.loads(ln)["time"][:10] >= cutoff]
        kept.append(json.dumps({"time": now.isoformat(), "incident": incident}))
        condition = {"IfMatch": etag} if etag else {"IfNoneMatch": "*"}
        try:
            self.client.put_object(
                Bucket=self.bucket,
                Key=self.key,
                Body=("\n".join(kept) + "\n").encode(),
                ContentType="application/x-ndjson",
                **condition,
            )
        except ClientError as error:
            if error.response.get("Error", {}).get("Code") in CONFLICTS:
                return False
            raise
        return True
