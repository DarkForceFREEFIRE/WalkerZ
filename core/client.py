import json
import logging
from typing import Type, Union
import httpx
from google.protobuf import json_format, message

from core.crypto import aes_cbc_encrypt, decode_protobuf
from core.auth import get_token_info, SUPPORTED_REGIONS

logger = logging.getLogger(__name__)

# OB56 Configurations matching jwt_protocol.py
RELEASE_VERSION = "OB56"
PLAY_VERSION = "1.135.3"
UNITY_VERSION = "2018.4.12f1"
UNITY_USER_AGENT = f"UnityPlayer/{UNITY_VERSION} (UnityWebRequest/1.0, libcurl/8.5.0-DEV)"

# Reusable client with connection pooling and HTTP/2 support
_client: httpx.AsyncClient | None = None

def get_http_client() -> httpx.AsyncClient:
    global _client
    if _client is None or _client.is_closed:
        _client = httpx.AsyncClient(
            http2=True,
            verify=False,
            timeout=httpx.Timeout(15.0, connect=5.0)
        )
    return _client


async def dispatch_freefire_request(
    region: str,
    endpoint: str,
    raw_payload: bytes,
    response_class: Union[Type[message.Message], message.Message]
) -> dict:
    region = region.upper()
    if region not in SUPPORTED_REGIONS:
        raise ValueError(f"Unsupported region: {region}")

    # 1. Encrypt protobuf payload with OB56 AES key
    data_enc = aes_cbc_encrypt(raw_payload)
    token, lock, server = await get_token_info(region)

    # Ensure Authorization has the Bearer prefix
    auth_header = token if token.startswith("Bearer ") else f"Bearer {token}"

    # 2. OB56 Game Service Headers
    headers = {
        'User-Agent': UNITY_USER_AGENT,
        'Connection': "Keep-Alive",
        'Accept-Encoding': "gzip, deflate",
        'Content-Type': "application/octet-stream",
        'Authorization': auth_header,
        'X-Unity-Version': UNITY_VERSION,
        'X-GA': "v1 1",
        'ReleaseVersion': RELEASE_VERSION,
        'Ob_VeR': RELEASE_VERSION,
        'PlAy_VeR': PLAY_VERSION,
    }

    client = get_http_client()
    url = server.rstrip("/") + "/" + endpoint.lstrip("/")

    resp = await client.post(url, content=data_enc, headers=headers)
    resp.raise_for_status()

    # 3. Decode response (handling 64-byte prefix, decompression, and decryption)
    target_cls = response_class if isinstance(response_class, type) else response_class.__class__
    proto_msg = decode_protobuf(resp.content, target_cls)

    # 4. Direct conversion from Protobuf message to Python dict
    try:
        return json_format.MessageToDict(
            proto_msg,
            preserving_proto_field_name=True,
            always_print_fields_with_no_presence=True
        )
    except TypeError:
        return json_format.MessageToDict(
            proto_msg,
            preserving_proto_field_name=True,
            including_default_value_fields=True
        )
