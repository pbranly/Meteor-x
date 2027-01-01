"""Selection of weather-satellite passes for automatic reception."""

POLICIES = ("m2-3", "m2-4", "both")
SATELLITES = {"m2-3": 57166, "m2-4": 59051}


def select_passes(passes, policy="both"):
    """Keep the highest-elevation pass when reception windows overlap."""
    policy = policy if policy in POLICIES else "both"
    allowed = set(SATELLITES.values()) if policy == "both" else {SATELLITES[policy]}
    candidates = [p for p in passes if p.sat.norad in allowed]
    chosen = []
    for p in sorted(candidates, key=lambda p: (-p.max_el, p.aos, p.sat.norad)):
        if not any(p.aos < q.los and q.aos < p.los for q in chosen):
            chosen.append(p)
    return sorted(chosen, key=lambda p: (p.aos, p.sat.norad))
