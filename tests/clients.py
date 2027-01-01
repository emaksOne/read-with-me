"""The devices that can reach the app, as test clients of the same app."""

from fastapi import FastAPI
from fastapi.testclient import TestClient

from read_with_me.config import Config
from read_with_me.pairing import Pairing
from read_with_me.phone_network import PhoneNetwork

APP_NAME = "read-with-me.local"
MAC_NAME = "readers-mac.local"
MAC_IP = "192.168.1.20"
PHONE_IP = "192.168.1.50"
NETWORK = PhoneNetwork(local_name=MAC_NAME, ip_address=MAC_IP)


def mac_client(app: FastAPI, address: str = "127.0.0.1") -> TestClient:
    """The Mac's own browser. A Mac opening one of its own addresses connects from it too."""
    return TestClient(app, base_url=f"http://{address}:8000", client=(address, 50000))


def other_device(app: FastAPI, host: str = MAC_NAME) -> TestClient:
    """A device on the Wi-Fi: a stranger until it opens the pairing link."""
    return TestClient(app, base_url=f"http://{host}:8000", client=(PHONE_IP, 50000))


def paired_phone(app: FastAPI, config: Config) -> TestClient:
    phone = other_device(app)
    phone.get("/pair", params={"key": Pairing(config.data_dir).secret()})
    return phone
