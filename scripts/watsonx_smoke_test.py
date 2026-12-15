"""
Smoke test: verify watsonx.ai credentials, list available chat models,
and send one message to ibm/granite-4-h-small (or the first available
Granite instruct model if that exact ID is not listed).

Usage:
    .venv/bin/python scripts/watsonx_smoke_test.py

Requires .env with WATSONX_URL, WATSONX_APIKEY, WATSONX_PROJECT_ID.
The API key is never printed or logged.
"""
import os
import sys

from dotenv import load_dotenv
from ibm_watsonx_ai import APIClient, Credentials
from ibm_watsonx_ai.foundation_models import ModelInference

PREFERRED_MODEL = "ibm/granite-4-h-small"


def _find_model(client: APIClient) -> str:
    """Return PREFERRED_MODEL if available, else the first Granite instruct model."""
    print("\n--- Available chat models ---")
    client.foundation_models.ChatModels.show()

    # Collect model IDs from the full models list to find a fallback.
    all_models = client.foundation_models.get_model_specs()
    ids = [
        m["model_id"]
        for m in all_models.get("resources", [])
        if "model_id" in m
    ]

    if PREFERRED_MODEL in ids:
        return PREFERRED_MODEL

    # Fall back to the first Granite instruct model in the list.
    granite_instruct = [
        mid for mid in ids
        if mid.startswith("ibm/granite") and "instruct" in mid
    ]
    if granite_instruct:
        chosen = granite_instruct[0]
        print(f"\n⚠  '{PREFERRED_MODEL}' not found — falling back to '{chosen}'")
        return chosen

    print(f"\n⚠  '{PREFERRED_MODEL}' not found and no Granite instruct fallback available.")
    print("    Available IDs:", ids[:10])
    sys.exit(1)


def main() -> None:
    load_dotenv()

    url = os.environ.get("WATSONX_URL")
    api_key = os.environ.get("WATSONX_APIKEY")
    project_id = os.environ.get("WATSONX_PROJECT_ID")

    missing = [k for k, v in [("WATSONX_URL", url), ("WATSONX_APIKEY", api_key),
                               ("WATSONX_PROJECT_ID", project_id)] if not v]
    if missing:
        print(f"ERROR: missing environment variable(s): {', '.join(missing)}")
        sys.exit(1)

    print(f"Connecting to {url} ...")
    credentials = Credentials(url=url, api_key=api_key)
    client = APIClient(credentials=credentials, project_id=project_id)

    model_id = _find_model(client)

    model = ModelInference(
        model_id=model_id,
        credentials=credentials,
        project_id=project_id,
        params={"temperature": 0, "max_tokens": 100},
    )

    messages = [
        {
            "role": "user",
            "content": (
                'Reply with exactly: "watsonx connection OK". '
                "Then on a new line, state your model name."
            ),
        }
    ]

    print(f"\nSending test message to '{model_id}' ...")
    response = model.chat(messages=messages)

    text = response["choices"][0]["message"]["content"]
    returned_model_id = response.get("model_id", model_id)

    print("\n--- Reply ---")
    print(text)
    print(f"\nmodel_id: {returned_model_id}")


if __name__ == "__main__":
    main()
