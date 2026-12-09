"""Optional hosted proposal model. Only the pinned free route is available."""

import http.client
import json
import os
import time

from .generators import CORPUS


MODEL = "google/gemma-4-26b-a4b-it:free"
PROMPT = (
    "Test a synthetic local binary parser. Return only one JSON array of 0 to 256 "
    "decimal byte integers. No Markdown. Header: 69,70,1,command,lengthLo,lengthHi. "
    "Length is little endian, max payload 64. Command 1 PING needs no payload, "
    "2 READ_SENSOR needs one byte (0 or 1), 3 ECHO copies any allowed payload. "
    "Explore distinct valid and malformed cases. Normal examples: "
    + json.dumps([list(data) for data in CORPUS])
)


class OpenRouter:
    """One instance per trial. No automatic provider retries or fallback models."""

    next_call = 0.0

    def __init__(self, seed):
        if not os.getenv("OPENROUTER_API_KEY"):
            raise ValueError("Set OPENROUTER_API_KEY to run the hosted model")
        self.seed = seed
        self.history = []
        self.requests = []

    def ready(self, deadline):
        # Sequential runs share the free endpoint's 20 requests/minute allowance.
        delay = OpenRouter.next_call - time.monotonic()
        if delay > 0:
            time.sleep(min(delay, max(0, deadline - time.monotonic())))
        return time.monotonic() < deadline

    def __call__(self, index, feedback):
        context = {"index": index, "trial": self.seed, "recent": self.history[-3:]}
        if feedback is not None:
            context["last_outcome"] = feedback
        body = {"model": MODEL, "max_tokens": 512, "temperature": 0.3,
                "provider": {"max_price": {"prompt": 0, "completion": 0, "request": 0}},
                "messages": [{"role": "system", "content": PROMPT},
                             {"role": "user", "content": json.dumps(context)}]}
        entry = {"request": body, "usage": None}
        self.requests.append(entry)
        OpenRouter.next_call = time.monotonic() + 3.1
        connection = http.client.HTTPSConnection("openrouter.ai", timeout=15)
        try:
            connection.request("POST", "/api/v1/chat/completions",
                               body=json.dumps(body).encode(),
                               headers={"Content-Type": "application/json",
                                        "Authorization": "Bearer " + os.environ["OPENROUTER_API_KEY"]})
            response = connection.getresponse()
            entry["status"] = response.status
            if response.status != 200:
                raise RuntimeError("provider rejected request")
            raw = response.read(65537)
            if len(raw) > 65536:
                raise ValueError("provider response too large")
            data = json.loads(raw)
            entry["served_model"] = data.get("model")
            entry["provider"] = data.get("provider")
            usage = data.get("usage") or {}
            entry["usage"] = {key: usage.get(key) for key in
                              ("prompt_tokens", "completion_tokens", "total_tokens", "cost")}
            content = data["choices"][0]["message"]["content"]
            if isinstance(content, str) and len(content) <= 2048:
                self.history.append(content)
                entry["response"] = content
            return content
        finally:
            connection.close()
