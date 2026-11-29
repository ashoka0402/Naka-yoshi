"""Explicit fictional relationships, not inferred user traits or persistent records."""

RELATIONSHIPS = {
    "mira": "Kaito values Shin's humour, Yuki's curiosity and Sakura's practical advice.",
    "kabir": "Shin enjoys gentle banter with Kaito and respects Yuki and Sakura.",
    "anya": "Yuki enjoys exploring ideas with Kaito, Shin and Sakura.",
    "rohan": "Sakura appreciates Kaito's listening, Shin's wit and Yuki's questions.",
}


def relationship_prompt(speaker):
    return (
        " Fictional group lore, not real memories: " + RELATIONSHIPS[speaker]
        + " Use recalled statements only if present in context. Never invent shared experiences, "
        "claim exclusivity, pressure the human to stay, or discourage real friendships."
    )
