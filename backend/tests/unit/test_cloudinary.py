import pytest

from src.core.cloudinary import Cloudinary

CLIENT = Cloudinary("demo", "123", "abcd")


def test_signature_matches_cloudinary():
    # Ejemplo de la documentación para subidas
    assert CLIENT.sign({
        "eager": "w_400,h_300,c_pad|w_260,h_200,c_crop",
        "public_id": "sample_image", "timestamp": 1315060510,
    }) == "bfd09f95f331f558cbd1320e67aa8d488770583e"

    # Valores de los tests del SDK oficial para respuestas. El ejemplo de la
    # documentación de respuestas no sirve: su resultado es el de otro texto.
    sdk = Cloudinary("demo", "123", "X7qLTrsES31MzxxkxPPA-pAGGfU")
    assert sdk.is_authentic("tests/logo.png", 1, "08d3107a5b2ad82e7d82c0b972218fbf20b5b1e0")
    assert sdk.is_authentic(
        "tests/logo.png", 1, "cc69ae4ed73303fbf4a55f2ae5fc7e34ad3a5c387724bfcde447a2957cacdfea"
    )


def test_is_authentic():
    good = CLIENT.sign({"public_id": "sample", "version": 1})
    assert CLIENT.is_authentic("sample", 1, good)
    assert CLIENT.is_authentic("sample", 1, CLIENT.sign({"public_id": "sample", "version": 1}, "sha256"))
    assert not CLIENT.is_authentic("otra", 1, good)
    assert not CLIENT.is_authentic("sample", 2, good)
    assert not CLIENT.is_authentic("sample", 1, "")


def test_ticket_never_contains_the_secret():
    _, fields = CLIENT.upload_ticket("carpeta/foto")
    assert "abcd" not in fields.values()
    assert fields["public_id"] == "carpeta/foto"
    signed = {k: v for k, v in fields.items() if k not in ("api_key", "signature")}
    assert fields["signature"] == CLIENT.sign(signed)
    assert "abcd" not in repr(CLIENT)


@pytest.mark.parametrize("url", [
    "", "cloudinary://api_key:api_secret@cloud_name",
    "cloudinary://<your_api_key>:<your_api_secret>@demo", "cloudinary://123:<abc>@demo",
])
def test_placeholder_means_not_configured(url):
    assert Cloudinary.from_url(url) is None


def test_reads_url():
    client = Cloudinary.from_url(" cloudinary://123:a-B_9@mi-nube ")
    assert (client.cloud_name, client.api_key, client.api_secret) == ("mi-nube", "123", "a-B_9")
