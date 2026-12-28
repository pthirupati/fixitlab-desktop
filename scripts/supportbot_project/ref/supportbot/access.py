"""Who may see which chunk."""

_VISIBLE = {"public": {"public"}, "staff": {"public", "internal"}}


def visible(chunks, audience):
    """The chunks this audience may read. An unknown audience gets public content only."""
    allowed = _VISIBLE.get(audience, _VISIBLE["public"])
    return [chunk for chunk in chunks if chunk.get("audience") in allowed]
