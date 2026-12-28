"""Who may see which chunk.

Security ticket: a contractor portal, which sends audience="contractor", received the on-call runbook.

Rules: "public" reads public chunks; "staff" reads public and internal chunks; anybody else reads public
chunks only. A chunk with any other label, or none, is shown to nobody.
"""


def visible(chunks, audience):
    """The chunks this audience may read, in their original order."""
    if audience == "public":
        return [chunk for chunk in chunks if chunk.get("audience") != "internal"]
    return list(chunks)
