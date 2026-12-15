"""Read the Groq key from Secrets Manager at start-up, with the runtime's role."""

from typing import Any

DEFAULT_SECRET = "pipeline-medic/groq-api-key"


class SecretError(Exception):
    """The key could not be read. The message never holds the key."""


def load_secret(client: Any, secret_id: str) -> str:
    from botocore.exceptions import BotoCoreError, ClientError

    try:
        value = client.get_secret_value(SecretId=secret_id).get("SecretString")
    except ClientError as error:
        # The error code only: the message can hold account ids or ARNs
        code = error.response.get("Error", {}).get("Code", "unknown")
        raise SecretError(f"cannot read the secret ({code})") from None
    except BotoCoreError as error:
        raise SecretError(f"cannot read the secret ({type(error).__name__})") from None
    if not isinstance(value, str) or not value.strip():
        raise SecretError("the secret is empty: put the key in first")
    return value.strip()
