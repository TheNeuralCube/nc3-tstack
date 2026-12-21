"""Classify a direct council command locally. This helper has no execution authority."""
import json
import re
import sys


def route(text):
    s = text.strip().casefold().replace("’", "'")
    if re.search(r"\b(no|skip|avoid|never|without|don't|do not|cancel|stop|not|cannot|can't|hold off)\b", s):
        return "none"
    s = re.sub(r'“[^”]*”|"[^"]*"|`[^`]*`|(?<!\w)\'[^\']*\'(?!\w)', "", s).strip()
    if not s or re.match(r"^(what|why|when|how|did|does|is|was|has|the|our|show|list|explain)\b", s):
        return "none"
    s = re.sub(r"^(?:(?:please|can you|could you|would you|let's|run|start|use|launch|ask|set up|the|a|an)\s+)+", "", s)
    if re.match(r"^/?(?:(?:full|architecture|review) council|review loop|sol loop|final pass) (status|history|results|minutes)\b", s):
        return "none"
    for name, tier in (("architecture", "architecture"), ("review", "panel")):
        if re.match(rf"^[/$]?nc3-delivery-{name}-council-skill\b", s):
            return "full" if tier == "panel" and re.search(r"\bfull\b", s) else tier
    for pattern, tier in ((r"architecture council|architectural council|final pass", "architecture"),
                          (r"full council", "full"), (r"sol loop", "sol"), (r"review loop", "loop"),
                          (r"review council|council", "panel")):
        if re.match(rf"^/?(?:{pattern})\b", s):
            if re.match(r"^/?council (pack|election|meeting|votes|member|members|minutes|status)\b", s):
                return "none"
            return tier
    return "none"


if __name__ == "__main__":
    print(json.dumps(dict(route=route(" ".join(sys.argv[1:])), external_authority=False)))
