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
