import json
import math
import re
from collections import Counter
from pathlib import Path

KB_DIR = Path("data/knowledge")
CHUNKS_PATH = KB_DIR / "chunks.json"

_STOP = {
    "the", "a", "an", "is", "are", "was", "were", "in", "on", "at", "to", "for",
    "of", "and", "or", "if", "can", "i", "my", "me", "we", "by", "be", "with",
    "from", "as", "it", "this", "that", "what", "how", "when", "do", "does",
}


def _tokenize(text):
    return [w for w in re.findall(r"[a-z0-9]+", (text or "").lower()) if len(w) > 1 and w not in _STOP]


def build_chunks():
    chunks = []
    if not KB_DIR.exists():
        return chunks
    for md in sorted(KB_DIR.glob("*.md")):
        raw = md.read_text()
        parts = re.split(r"(?m)^# ", raw)
        for idx, part in enumerate(parts):
            part = part.strip()
            if not part:
                continue
            lines = part.splitlines()
            title = lines[0].strip()
            tags = []
            body_lines = []
            for ln in lines[1:]:
                if ln.lower().startswith("tags:"):
                    tags = [t.strip().lower() for t in ln.split(":", 1)[1].split(",") if t.strip()]
                else:
                    body_lines.append(ln)
            body = "\n".join(body_lines).strip()
            if not body:
                continue
            chunks.append({
                "id": f"{md.stem}_{idx}",
                "source": md.name,
                "section": title,
                "tags": tags,
                "text": body,
            })
    CHUNKS_PATH.write_text(json.dumps(chunks, indent=2))
    return chunks


def _load_chunks():
    if CHUNKS_PATH.exists():
        try:
            data = json.loads(CHUNKS_PATH.read_text())
            if data:
                return data
        except Exception:
            pass
    return build_chunks()


def retrieve_policy(query, top_k=3):
    chunks = _load_chunks()
    if not chunks:
        return []
    q_toks = _tokenize(query)
    if not q_toks:
        return []

    docs = []
    df = Counter()
    for c in chunks:
        full = f"{c['section']} {' '.join(c.get('tags', []))} {c['text']}"
        toks = _tokenize(full)
        tf = Counter(toks)
        docs.append((c, tf, len(toks)))
        for term in tf:
            df[term] += 1

    n_docs = len(docs)
    avg_dl = sum(dl for _, _, dl in docs) / max(1, n_docs)
    k1, b = 1.5, 0.75

    scored = []
    for c, tf, dl in docs:
        score = 0.0
        section_l = c["section"].lower()
        tags_set = set(c.get("tags", []))
        for t in q_toks:
            if t in tf:
                idf = math.log(1.0 + (n_docs - df[t] + 0.5) / (df[t] + 0.5))
                denom = tf[t] + k1 * (1.0 - b + b * (dl / max(1.0, avg_dl)))
                score += idf * (tf[t] * (k1 + 1.0)) / denom
            if t in tags_set:
                score += 1.2
            if t in section_l:
                score += 0.8
        if score > 0:
            scored.append((score, c))

    scored.sort(key=lambda x: x[0], reverse=True)
    return [
        {
            "id": c["id"],
            "source": c["source"],
            "section": c["section"],
            "text": c["text"],
            "score": round(s, 3),
        }
        for s, c in scored[:top_k]
    ]
