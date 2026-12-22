import gzip
import zlib
from typing import Type
from Crypto.Cipher import AES
from Crypto.Util.Padding import pad, unpad
from google.protobuf import message
from google.protobuf.message import DecodeError

MAIN_KEY = b'4>!?DMF*4U+:T$.4'
MAIN_IV = b'tru1*eN!tIC.b}j~'
RESPONSE_PREFIX_SIZE = 64


def aes_cbc_encrypt(plaintext: bytes) -> bytes:
    """Pad and encrypt plaintext using OB56 AES-128-CBC."""
    cipher = AES.new(MAIN_KEY, AES.MODE_CBC, MAIN_IV)
    return cipher.encrypt(pad(plaintext, AES.block_size))


def aes_cbc_decrypt(ciphertext: bytes) -> bytes:
    """Decrypt and unpad ciphertext using OB56 AES-128-CBC."""
    cipher = AES.new(MAIN_KEY, AES.MODE_CBC, MAIN_IV)
    return unpad(cipher.decrypt(ciphertext), AES.block_size)


def encode_varint(value: int) -> bytes:
    """Safely encode positive integers to protobuf varint format."""
    if value < 0:
        raise ValueError("Protobuf varint does not accept negative integers")
    res = bytearray()
    while value > 0x7F:
        res.append((value & 0x7F) | 0x80)
        value >>= 7
    res.append(value)
    return bytes(res)


def decompress_body(data: bytes) -> bytes:
    """Handle gzip / zlib / raw deflate if the server returned compressed bytes."""
    for decompress in (gzip.decompress, zlib.decompress,
                       lambda v: zlib.decompress(v, -zlib.MAX_WBITS)):
        try:
            return decompress(data)
        except (OSError, EOFError, zlib.error):
            pass
    return data


def decode_protobuf(raw_response: bytes, message_class: Type[message.Message]) -> message.Message:
    """
    Safely unpacks Free Fire MajorLogin responses by handling:
    1. Direct parse
    2. Gzip/Zlib decompression
    3. AES Decryption (if encrypted)
    4. 64-byte response header slicing
    """
    # 1. Probe direct parse
    instance = message_class()
    try:
        instance.ParseFromString(raw_response)
        return instance
    except DecodeError:
        pass

    # 2. Decompress & probe decryption
    decompressed = decompress_body(raw_response)
    candidates = [decompressed]

    if decompressed and len(decompressed) % AES.block_size == 0:
        try:
            decrypted = aes_cbc_decrypt(decompressed)
            candidates.append(decompress_body(decrypted))
        except (ValueError, KeyError):
            pass

    # 3. Check with the 64-byte prefix skipped, then fallback scans
    for candidate in candidates:
        offsets = [RESPONSE_PREFIX_SIZE] if len(candidate) > RESPONSE_PREFIX_SIZE else []
        offsets.extend(range(min(RESPONSE_PREFIX_SIZE, len(candidate))))

        for offset in offsets:
            instance = message_class()
            try:
                instance.ParseFromString(candidate[offset:])
                return instance
            except DecodeError:
                continue

    raise ValueError("Failed to deserialize protobuf: data is corrupt, bad key, or unknown offset.")
