"""Synonym- and inflection-aware term matching.

terms() in services.py yields surface words. canonical() maps each word to a
comparison key so that "pipelines" matches "pipeline", "k8s" matches
"kubernetes" and "machine learning" matches "ML". Matching uses these keys;
anything shown to the user keeps the original words.
"""
import re

# Single-word aliases: variant -> canonical key. Keep this to unambiguous
# technical abbreviations; a wrong alias would hide a real unsupported claim.
ALIASES = {
    "k8s": "kubernetes",
    "js": "javascript",
    "ts": "typescript",
    "postgres": "postgresql",
    "psql": "postgresql",
    "golang": "go",
    "py": "python",
    "ml": "machine-learning",
    "ai": "artificial-intelligence",
    "llms": "llm",
    "nlp": "natural-language-processing",
    "rag": "retrieval-augmented-generation",
    "gcp": "google-cloud",
    "aws": "amazon-web-services",
    "ci/cd": "cicd",
    "ci": "cicd",
    "cd": "cicd",
    "tf": "terraform",
    "sklearn": "scikit-learn",
    "powerbi": "power-bi",
    "nodejs": "node.js",
    "node": "node.js",
    "reactjs": "react",
    "react.js": "react",
    "vuejs": "vue",
    "vue.js": "vue",
}

# Multi-word phrases found in the text add their canonical key.
PHRASES = {
    "machine learning": "machine-learning",
    "artificial intelligence": "artificial-intelligence",
    "large language model": "llm",
    "large language models": "llm",
    "natural language processing": "natural-language-processing",
    "retrieval augmented generation": "retrieval-augmented-generation",
    "retrieval-augmented generation": "retrieval-augmented-generation",
    "google cloud": "google-cloud",
    "amazon web services": "amazon-web-services",
    "continuous integration": "cicd",
    "continuous delivery": "cicd",
    "continuous deployment": "cicd",
    "power bi": "power-bi",
}

# Irregular and very short verb forms the stemmer cannot reduce: form -> base.
IRREGULAR = {
    "built": "build", "led": "lead", "wrote": "write", "written": "write",
    "ran": "run", "made": "make", "drove": "drive", "driven": "drive",
    "grew": "grow", "grown": "grow", "began": "begin", "begun": "begin",
    "taught": "teach", "brought": "bring", "sought": "seek", "won": "win",
    "spoke": "speak", "chose": "choose", "chosen": "choose", "set": "set",
    "used": "use", "uses": "use",
}

# Verbs that make the same claim, keyed by their stems. Deliberately excludes
# verbs that claim scope or seniority (own, lead, manage, architect): rewording
# "maintained" as "owned" should still be flagged.
VERB_GROUPS = {
    "run": "operat", "operat": "operat",
    "build": "build", "develop": "build", "creat": "build", "implement": "build",
    "use": "use", "utiliz": "use", "leverag": "use",
}

# Words whose endings look like inflections but are not.
NO_STEM = {
    "kubernetes", "aws", "postgres", "redis", "pandas", "jenkins", "ios", "analysis",
    "business", "process", "access", "status", "series", "express", "less", "class",
    "news", "devops", "mlops", "sales", "always", "ops", "js", "css", "sass", "rss",
}


def stem(word: str) -> str:
    """A deliberately light stemmer: plural and common verb endings only."""
    if word in NO_STEM or len(word) <= 3 or not word.isalpha():
        return word
    for suffix, replacement in (
        ("ations", "ate"), ("ation", "ate"), ("ments", ""), ("ment", ""),
        ("ies", "y"), ("ing", ""), ("ed", ""), ("es", ""), ("s", ""),
    ):
        if word.endswith(suffix) and len(word) - len(suffix) >= 3:
            base = word[: -len(suffix)] + replacement
            # Undo consonant doubling: "scaled"/"scaling" -> "scal", "running" -> "run".
            if len(base) > 3 and base[-1] == base[-2] and base[-1] not in "lsz":
                base = base[:-1]
            return base.rstrip("e") if len(base) > 4 else base
    return word.rstrip("e") if len(word) > 4 else word


def canonical(word: str) -> str:
    word = word.lower()
    word = IRREGULAR.get(word, word)
    key = ALIASES.get(word) or stem(word)
    return VERB_GROUPS.get(key, key)


def keyed_terms(text: str, words: set[str]) -> dict[str, str]:
    """Map canonical key -> original word for the words of text.

    Known phrases ("machine learning") become one key, and their component words
    are dropped so they are not matched separately.
    """
    lowered = re.sub(r"\s+", " ", (text or "").lower())
    keys, covered = {}, set()
    for phrase, key in PHRASES.items():
        if re.search(rf"(?<![a-z0-9]){re.escape(phrase)}(?![a-z0-9])", lowered):
            keys[key] = phrase
            covered.update(phrase.replace("-", " ").split())
    for word in sorted(words):
        if word not in covered:
            keys.setdefault(canonical(word), word)
    return keys


def key_set(text: str, words: set[str]) -> set[str]:
    """All keys for a source text: phrase keys plus every word's key."""
    return set(keyed_terms(text, words)) | {canonical(word) for word in words}
