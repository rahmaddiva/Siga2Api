"""Cek: fetch gagal saat panen ulang TIDAK boleh menimpa berkas yang sudah sah.

    python scripts/test_snapshot_guard.py

Tanpa jaringan: katalog dan `fetch` diganti tiruan.
"""
import importlib.util
import json
import os
import shutil
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
spec = importlib.util.spec_from_file_location("bs", os.path.join(ROOT, "scripts", "build_snapshot.py"))
bs = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bs)

bs.build_catalog = lambda token=None: {
    "verval": [{"reportName": "Tabel4", "reportCategory": "STUNTING2025",
                "reportDescription": "uji"}]
}


def dead_fetch(*a, **k):
    raise RuntimeError("jaringan putus (simulasi)")


bs.fetch = dead_fetch

out = tempfile.mkdtemp(prefix="siga-guard-")
path = os.path.join(out, "krs", "STUNTING2025__Tabel4__2026.json")
os.makedirs(os.path.dirname(path))
good = {"rows": [["01", "TAKISUNG", "5"]], "empty": False, "periodStatus": "match",
        "fetchedAt": "2026-10-21T16:19:10"}
with open(path, "w", encoding="utf-8") as f:
    json.dump(good, f)
before = open(path, "rb").read()

sys.argv = ["build_snapshot.py", "--out", out, "--only", "krs", "--years", "2026",
            "--months", "1", "--force", "--skip-monthly"]

bs.main()
assert open(path, "rb").read() == before, "berkas sah tertimpa stub error"
print("OK   berkas sah dipertahankan saat fetch gagal")

# Kontrol: tanpa berkas lama, kegagalan tetap dicatat.
os.remove(path)
bs.main()
stub = json.load(open(path, encoding="utf-8"))
assert stub.get("error"), "stub error tidak ditulis saat tidak ada berkas lama"
print("OK   stub error ditulis saat tidak ada berkas lama:", stub["error"][:40])

shutil.rmtree(out)
