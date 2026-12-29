"""Fast exact content fingerprints for large trusted in-process row collections."""
import hashlib
import pickle


class _DigestWriter:
    def __init__(self):
        self.digest = hashlib.sha256()

    def write(self, data):
        self.digest.update(data)
        return len(data)


def row_cache_digest(rows):
    # Native serialization preserves types and list order while avoiding
    # Streamlit's recursive per-field hashing. Stream directly into the hash
    # so no second full snapshot byte string needs to be retained in memory.
    # No deserialization or time-based TTL.
    writer = _DigestWriter()
    pickle.Pickler(writer, protocol=5).dump(rows)
    return writer.digest.hexdigest()
