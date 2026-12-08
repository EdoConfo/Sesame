# Crypto adapters

Implementations of the ports in `sesame/ports/crypto.py`:

| Port | What it protects |
| --- | --- |
| `EmbeddingCipher` | Voiceprints and prosodic baselines, encrypted before upload |
| `AnswerHasher` | Expected answers, hashed with a salt like passwords |
| `NameKeyer` | Claimed names, reduced to a keyed hash used for lookup |
| `NameCipher` | Claimed names, encrypted for the admin list |

## Fake (`fake.py`) — tests only

`FakeEmbeddingCipher`, `FakeAnswerHasher`, `FakeNameKeyer` and `FakeNameCipher` let the
services and the API run offline, with no key and no secret.

**They are not secure and must never protect real data.** The ciphers XOR the data with a fixed
key written in the source code (an HMAC tag makes altered ciphertexts fail, as with the real
cipher), the hasher is a single round of SHA-256 and the name keyer uses the same public key.
Salts come from a deterministic sequence, so tests are repeatable.

## Real adapters (`fernet_scrypt.py`)

| Class | Port | How |
| --- | --- | --- |
| `FernetEmbeddingCipher` | `EmbeddingCipher` | Fernet over the value count, the float32 values and the model name |
| `ScryptAnswerHasher` | `AnswerHasher` | scrypt with the cost and salt length of `security.scrypt` in the configuration |
| `HmacNameKeyer` | `NameKeyer` | HMAC-SHA256 with a key derived from the team key (HKDF-SHA256) |
| `FernetNameCipher` | `NameCipher` | Fernet with the same key as the embeddings |

The ciphers and the keyer take the team key, read from `SESAME_ENCRYPTION_KEY` by
`load_encryption_key()`; the hasher needs no key, only `ScryptSettings`:

```python
key = load_encryption_key()
cipher = FernetEmbeddingCipher(key)
hasher = ScryptAnswerHasher(settings.security.scrypt)
```

A missing or invalid key raises `KeyMissingError`. The key is never logged and never appears in
an exception message or in the representation of an adapter. See `docs/SETUP.md` for how to
generate it.

Ciphertexts are raw Fernet tokens, not their base64 text form: base64 decoding tolerates a missing
padding character, so a truncated text token could pass, while every raw byte is covered by the
HMAC tag. To read one with `Fernet` directly, base64-encode it first.

Embeddings are stored as float32, the precision the models produce: a value with more precision
comes back rounded to float32, and a value beyond the float32 range (about 3.4e38 in magnitude)
makes `encrypt` raise `EmbeddingRangeError`. Fernet tokens include a timestamp but no expiry is
enforced, so old profiles stay readable. Key rotation is not supported yet.

## Contract suite

Every adapter here must pass the contract suite in `tests/contracts/test_crypto.py`. To run it
against a new adapter, subclass the contract classes in `tests/adapters/crypto/` and override
their fixture, as `tests/adapters/crypto/test_crypto_fake.py` does for the fake:

```python
class TestMyEmbeddingCipher(EmbeddingCipherContract):
    @pytest.fixture
    def cipher(self) -> EmbeddingCipher:
        return MyEmbeddingCipher()
```
