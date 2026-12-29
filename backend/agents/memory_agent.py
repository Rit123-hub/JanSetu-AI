"""Agent 03: local multilingual dense embeddings and grounded historical evidence.

Only the vetted synthetic history is indexed. The policy service controls access.
This agent never changes a ticket, category, SLA, department or case status.
"""
import argparse
from datetime import date
from functools import lru_cache
import hashlib
import json
import os
from pathlib import Path
import tempfile
from threading import Lock
from typing import Literal
from zipfile import BadZipFile

from backend.agents import intake_agent
from backend.services import datasets

MODEL = "intfloat/multilingual-e5-small"
DIMENSION = 384
VERSION = 1
TOP_K = 5
MIN_SIMILARITY = .75
DEFAULT_INDEX = Path(__file__).resolve().parents[2] / "data" / "processed" / "case_memory.npz"
_encoder_lock = Lock()


class MemoryUnavailable(Exception):
    pass


def index_path():
    return Path(os.environ.get("JANSETU_MEMORY_INDEX", DEFAULT_INDEX))


def allowed_history(dataset):
    """Consult both historical flags and today's category master."""
    return [
        row for row in dataset.history
        if not (
            datasets.field_bool(row["sensitive"])
            or datasets.field_bool(row["identity_hiding"])
            or dataset.categories[row["category_id"]].sensitive
            or dataset.categories[row["category_id"]].identity_hiding
        )
    ]


def fingerprint(dataset):
    # Include policy and complete history, not just complaint embeddings.
    raw = json.dumps({
        "version": VERSION, "model": MODEL,
        "categories": {k: v.model_dump(mode="json") for k, v in dataset.categories.items()},
        "history": dataset.history,
    }, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def np_module():
    try:
        import numpy as np
        return np
    except ImportError:
        raise MemoryUnavailable("Install the memory dependencies: pip install -r requirements-memory.txt") from None


@lru_cache(maxsize=1)
def get_encoder():
    try:
        from sentence_transformers import SentenceTransformer
        return SentenceTransformer(MODEL, device="cpu", trust_remote_code=False)
    except (ImportError, OSError, RuntimeError, ValueError):
        raise MemoryUnavailable("Cannot load the E5 embedding model. Install memory dependencies and allow its first download.") from None


def encode(texts, kind: Literal["query", "passage"]):
    # E5 requires these prefixes even for non-English text.
    with _encoder_lock:
        encoder = get_encoder()
        try:
            return encoder.encode(
                [f"{kind}: {intake_agent.redact(text)}" for text in texts],
                batch_size=32, normalize_embeddings=True, convert_to_numpy=True,
                show_progress_bar=kind == "passage",
            )
        except (OSError, RuntimeError, ValueError, TypeError):
            raise MemoryUnavailable("Local embedding failed. Check model installation and available memory.") from None


def normalized(vectors, count):
    np = np_module()
    arr = np.asarray(vectors, dtype=np.float32)
    if arr.shape != (count, DIMENSION) or not np.isfinite(arr).all():
        raise MemoryUnavailable("Invalid embedding shape or values.")
    norms = np.linalg.norm(arr, axis=1, keepdims=True)
    if (norms <= 1e-10).any() or not np.isfinite(norms).all():
        raise MemoryUnavailable("Invalid zero or nonfinite embedding.")
    return np.ascontiguousarray(arr / norms, dtype=np.float32)


def build_index(dataset=None, *, path=None, embed=None):
    dataset = dataset if dataset is not None else datasets.load_datasets()
    path = Path(path) if path is not None else index_path()
    embed = embed or encode
    rows = allowed_history(dataset)
    if not rows:
        raise MemoryUnavailable("No permitted synthetic historical cases.")
    print(f"Encoding {len(rows)} permitted records; excluding {len(dataset.history)-len(rows)} protected records.", flush=True)
    np = np_module()
    vectors = normalized(embed([r["complaint_text"] for r in rows], "passage"), len(rows))
    path.parent.mkdir(parents=True, exist_ok=True)
    # No pickle or untrusted FAISS binary deserialization. Persist the numeric
    # embeddings, rebuilding the small exact FAISS index in memory for search.
    temp = None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, suffix=".npz", delete=False) as f:
            temp = Path(f.name)
            np.savez_compressed(f, vectors=vectors,
                ids=np.array([r["grievance_id"] for r in rows]),
                fingerprint=np.array(fingerprint(dataset)), model=np.array(MODEL))
        os.replace(temp, path)
    except OSError:
        raise MemoryUnavailable("Could not save the local vector index.") from None
    finally:
        if temp is not None:
            temp.unlink(missing_ok=True)
    return {"indexed": len(rows), "excluded": len(dataset.history)-len(rows),
            "dimension": DIMENSION, "model": MODEL, "path": str(path)}


def load_index(dataset, path=None):
    np = np_module()
    path = Path(path) if path is not None else index_path()
    rows = allowed_history(dataset)
    if not path.is_file():
        raise MemoryUnavailable("Index not built. Run python -m backend.agents.memory_agent build")
    try:
        with np.load(path, allow_pickle=False) as saved:
            if saved["model"].item() != MODEL:
                raise MemoryUnavailable("Embedding model changed. Rebuild the memory index.")
            saved_ids=saved["ids"].tolist()
            requested=[r["grievance_id"] for r in rows]
            if saved["fingerprint"].item() == fingerprint(dataset) and saved_ids == requested:
                vectors=normalized(saved["vectors"],len(rows))
            elif dataset.version != "V1":
                # Reuse only a verified original synthetic corpus, never newly protected rows.
                base=datasets.load_datasets()
                original=[r["grievance_id"] for r in allowed_history(base)]
                if saved["fingerprint"].item()!=fingerprint(base) or saved_ids!=original:
                    raise MemoryUnavailable("Updated policy requires rebuilding the verified index.")
                positions={id:i for i,id in enumerate(original)}
                if any(id not in positions for id in requested):
                    raise MemoryUnavailable("Newly permitted history requires rebuilding the index.")
                original_vectors=normalized(saved["vectors"],len(original))
                vectors=normalized(original_vectors[[positions[id] for id in requested]],len(requested))
            else:
                raise MemoryUnavailable("Historical data or policy changed. Rebuild the memory index.")
    except (OSError, ValueError, KeyError, EOFError, TypeError, BadZipFile):
        raise MemoryUnavailable("Index unreadable. Rebuild the memory index.") from None
    return rows, vectors


def search_engine():
    try:
        import faiss
        return "FAISS IndexFlatIP"
    except (ImportError, OSError, RuntimeError):
        return "NumPy exact cosine"


def rank(vectors, query):
    """Cosine similarity, not a probability: both input matrices are unit norm."""
    np = np_module()
    try:
        import faiss
    except (ImportError, OSError, RuntimeError):
        # Mathematically equivalent exact search for this small corpus.
        scores = (vectors @ query[0]).tolist()
        return sorted(enumerate(scores), key=lambda p: (-p[1], p[0])), "NumPy exact cosine"
    try:
        index = faiss.IndexFlatIP(DIMENSION)
        index.add(vectors)
        scores, ids = index.search(query, len(vectors))
    except (RuntimeError, ValueError):
        raise MemoryUnavailable("FAISS search failed. Verify the local installation.") from None
    result = [(int(i), float(s)) for i, s in zip(ids[0], scores[0]) if i >= 0]
    return sorted(result, key=lambda p: (-p[1], p[0])), "FAISS IndexFlatIP"


def evidence(row, score):
    duration = None
    if row["resolution_date"] and row["status"] in ("Closed", "Resolved"):
        days = (date.fromisoformat(row["resolution_date"]) - date.fromisoformat(row["submission_date"])).days
        if days >= 0:
            duration = days
    return {
        "grievance_id": row["grievance_id"],
        "category_id": row["category_id"],
        "subcategory": row["subcategory"],
        "complaint": intake_agent.redact(row["complaint_text"]),
        "status": row["status"],
        "resolution": intake_agent.redact(row["resolution_text"]) if row["status"] in ("Closed", "Resolved") else "",
        "resolution_actor": row["resolution_actor"],
        "resolution_days": duration,
        "citizen_feedback": intake_agent.redact(row["citizen_feedback"]),
        "similarity": round(max(-1, min(1, score)), 4),
    }


def retrieve(complaint, category_id, dataset, *, embed=None, path=None, k=TOP_K):
    rows, vectors = load_index(dataset, path)
    embed = embed or encode
    query = normalized(embed([complaint], "query"), 1)
    ranked, engine = rank(vectors, query)
    matches = []
    # The policy category is fixed: retrieval may not substitute another one.
    for i, score in ranked:
        if rows[i]["category_id"] == category_id and score >= MIN_SIMILARITY:
            matches.append(evidence(rows[i], score))
            if len(matches) >= k:
                break
    return matches, engine


def main():
    parser = argparse.ArgumentParser(description="Build the safe local JanSetu memory index")
    parser.add_argument("command", choices=["build", "status"])
    args = parser.parse_args()
    try:
        ds = datasets.load_datasets()
        if args.command == "build":
            print(json.dumps(build_index(ds), indent=2))
        else:
            rows, _ = load_index(ds)
            print(json.dumps({"ready": True, "indexed": len(rows), "excluded":len(ds.history)-len(rows),
                              "model": MODEL, "dimension": DIMENSION, "search_engine": search_engine()}, indent=2))
    except (MemoryUnavailable, datasets.DatasetError) as exc:
        parser.exit(1, str(exc) + "\n")


if __name__ == "__main__":
    main()
