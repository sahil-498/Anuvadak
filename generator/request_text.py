"""Small routing-only normalization; preserve the original request for the LLM."""
import re


def routing_text(prompt: str) -> str:
    # A rejected domain is otherwise counted as positive TF-IDF evidence.
    text = re.sub(r"\b(?:don't|don’t|dont|do not)\s+(?:build|make|create|want|need|use)\b[^,;.]*?(?=\bbut\b|[,;.]|$)", " ", prompt, flags=re.I)
    text = re.sub(r"\bnot\s+an?\s+[^,;.]+?(?=\bbut\b|[,;.]|$)", " ", text, flags=re.I)
    return re.sub(r"\s+", " ", text).strip()


def schema_instructions(prompt: str) -> list[tuple[str, str, str, str | None]]:
    """Recognize bounded schema syntax, never bare record-action verbs."""
    instructions = []
    field = r"\b(add|remove)\s+(?:an?\s+|the\s+)?([a-z][a-z0-9_ ]*?)\s+field\s+(?:to|from|on)\s+(?:(?:each|every|the)\s+)?([a-z][a-z0-9_]*)\b"
    for match in re.finditer(field, prompt, re.I):
        instructions.append((match[1].lower(), "field", match[2].strip(), match[3]))
    # Existing explicit shorthand: "add emergency contact to each Patient".
    shorthand = r"\badd\s+(?:an?\s+)?([a-z][a-z0-9_ ]*?)\s+to\s+(?:each|every|the)\s+([a-z][a-z0-9_]*)\b"
    for match in re.finditer(shorthand, prompt, re.I):
        if not match[1].lower().endswith(" field"):
            instructions.append(("add", "field", match[1].strip(), match[2]))
    entity = r"\b(add|remove|exclude|omit)\s+(?:(?:an?|the)\s+)?([a-z][a-z0-9_]*)\s+entity\b"
    for match in re.finditer(entity, prompt, re.I):
        action = "add" if match[1].lower() == "add" else "remove"
        instructions.append((action, "entity", match[2], None))
    return instructions


def concept_text(prompt: str) -> str:
    """Remove grammatical prose in context; explicit schema names are restored below."""
    text = routing_text(prompt)
    text = re.sub(r"\bfor\s+efficient\s+operations\b", " ", text, flags=re.I)
    text = re.sub(r"\b(?:should\s+(?:be able to\s+)?keep|lets|let us)\b", " ", text, flags=re.I)
    text = re.sub(r"\bshould\s+(?=(?:track|manage|store|record|allow|support|provide)\b)", " ", text, flags=re.I)
    text = re.sub(r"\b(?:manage|managing)\s+(?:user\s+)?roles\b", " ", text, flags=re.I)
    text = re.sub(r"\band\s+roles\b", " ", text, flags=re.I)
    text = re.sub(r"\b(?:add|edit|update|delete|remove)\b", " ", text, flags=re.I)
    return text
