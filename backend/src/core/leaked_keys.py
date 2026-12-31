"""
Huellas SHA-256 de claves que estuvieron publicadas en el historial de este repo.
Son inservibles como claves, pero permiten avisar si alguna sigue en uso.
"""

import hashlib
import re

_LEAKED = {
    "dd10e52b32b10e0bde0b4c97347451425078e964cd8d13e0052fadc96340fc0d",
    "9a7d78b8ed7bee31c0c6a2a262ad2c1a7de24a4e9fe88e74f49d44f14df1abd5",
    "55a2aa619c852bbc2a756b83696b60ab1b91ab7163f3e0d8463da815fb93a268",
    "b15fc5ff29b201f98b15c5e6c896a3c5a17199aba61400bfe4447b09b0119523",
}


def is_leaked(value: str) -> bool:
    return hashlib.sha256(value.encode()).hexdigest() in _LEAKED


def database_password(url: str) -> str:
    match = re.match(r"^[^:]+://[^:/@]+:([^@]*)@", url)
    return match.group(1) if match else ""
