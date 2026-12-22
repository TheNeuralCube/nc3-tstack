"""Local source checks for rebuilt skills. --release also forbids pending upstream jobs."""
import argparse
import ast
from pathlib import Path
import re
import sys
import tomllib

ROOT = Path(__file__).resolve().parents[1]


def front(entry):
    raw = entry.split("---\n", 2)
    if len(raw) != 3 or raw[0]:
        raise ValueError("unrecognized front matter")
    lines = raw[1].splitlines()
    fields = dict(line.split(":", 1) for line in lines if ":" in line and not line.startswith(" "))
    body = fields["description"].strip()
    desc = (" ".join(s.strip() for s in lines if s.startswith(" ")) if body.startswith((">", "|"))
            else body.strip("'\"").replace("''", "'"))
    return fields["name"].strip(), body, desc


def imports(statements):
    for stmt in statements:
        if isinstance(stmt, ast.If):
            test = ast.unparse(stmt.test)
            if test in ("sys.platform != 'win32'", "sys.platform == 'win32'"):
                yield from imports(stmt.orelse if "!=" in test else stmt.body)
                continue
        if isinstance(stmt, ast.Import):
            yield from (n.name.split(".")[0] for n in stmt.names)
        if isinstance(stmt, ast.ImportFrom):
            yield (stmt.module or "").split(".")[0]
        yield from imports(ast.iter_child_nodes(stmt))


# A missing replacement must not make a mixed catalog look finished.
JOBS = {"review-council", "architecture-council", "leaving-pr-comments", "babysit-pr",
        "file-pr", "modernize", "full-send", "takeover", "catch-up", "hub-port", "council-pack"}


def coverage(registry):
    errors = []
    for job in sorted(JOBS):
        slug = f"nc3-delivery-{job}-skill"
        cfg = registry.get(slug, {})
        previous = {"review-council": ["council", "sol-loop"], "full-send": ["full-send", "full-stop"],
                    "architecture-council": [], "hub-port": [], "council-pack": []}.get(job, [job])
        if (cfg.get("job") != job or cfg.get("status") != "rebuilt" or cfg.get("upstream") != previous
                or (cfg.get("scope") == "operator") != (job == "council-pack")):
            errors.append(f"Missing or incorrect replacement for {job}")
    for slug, cfg in registry.items():
        if cfg.get("job") not in JOBS or slug != f"nc3-delivery-{cfg.get('job')}-skill":
            errors.append(f"Unexpected entry {slug}")
        for dep in cfg.get("requires", []):
            if cfg.get("scope") != "operator" and registry.get(dep, {}).get("scope") == "operator":
                errors.append(f"{slug} needs an operator-only dependency")
    return errors


def check(root=ROOT, release=False):
    meta = tomllib.loads((root / "skills.toml").read_text(encoding="utf-8"))
    registry = meta["skills"]
    total, errors, pending = 0, [], []
    actual = {p.parent.name for p in (root / "skills").glob("*/SKILL.md")}
    for slug in sorted(actual.symmetric_difference(registry)):
        errors.append(f"{slug} catalog and skill directories disagree")
    for slug, cfg in registry.items():
        folder = root / "skills" / slug
        try:
            entry = (folder / "SKILL.md").read_text(encoding="utf-8")
            name, body, desc = front(entry)
        except (ValueError, OSError, KeyError) as exc:
            errors.append(f"{slug} entry {exc}")
            continue
        size = len(desc.encode("utf-8"))
        if cfg["status"] == "rebuilt" and cfg.get("scope") != "operator":
            total += size
        for dep in cfg["requires"]:
            if dep not in registry or (cfg["status"] == "rebuilt" and registry[dep]["status"] != "rebuilt"):
                errors.append(f"{slug} unresolved dependency {dep}")
        if cfg["status"] == "upstream":
            pending.append(slug)
            continue
        if cfg["status"] != "rebuilt":
            errors.append(f"{slug} unrecognized status")
            continue
        print(f"CHECK {slug} description {size} bytes")
        if name != slug or f"# {slug}" not in entry.splitlines():
            errors.append(f"{slug} folder, name and H1 must agree")
        if not (0 < size <= 200 and body.startswith("'") and body.endswith("'")):
            errors.append(f"{slug} description size or quoting")
        for item in ("## Help", "### For the Operator", "### For the Agent", "## Version History",
                     f"nc3-tstack {cfg['job']} {meta['version']}"):
            if item not in entry:
                errors.append(f"{slug} missing {item}")
        for file in folder.rglob("*"):
            if not file.is_file() or "__pycache__" in file.parts:
                continue
            content = file.read_text(encoding="utf-8")
            if file.suffix == ".md":
                for link in re.findall(r"\]\(([^)]+)\)", content):
                    if link.startswith(("https://", "http://", "#")):
                        continue
                    relative = link.split("#")[0]
                    if ".." in Path(relative).parts or not (file.parent / relative).is_file():
                        errors.append(f"{slug}/{file.name} invalid link {link}")
            if file.suffix == ".py":
                tree = ast.parse(content, str(file))
                bad = set(imports(tree.body)) & {"fcntl", "termios", "pwd"}
                if bad:
                    errors.append(f"{file.name} unsupported imports {bad}")
            elif "scripts" in file.relative_to(folder).parts or (
                    content.startswith("#!") and "python" in content.splitlines()[0].lower()):
                errors.append(f"{file.name} scripts must have a .py suffix")
            if re.search(r"(?i)\b[A-Z]:[\\/](?:users|workspace)[\\/]", content):
                errors.append(f"{slug}/{file.name} local absolute path")
    print(f"Rebuilt leaf descriptions {total}/1500 bytes. Pending upstream ({len(pending)}): {', '.join(pending)}")
    if total > 1500:
        errors.append("Combined skill descriptions exceed 1500 bytes")
    if release:
        errors.extend(coverage(registry))
        sys.path.insert(0, str(ROOT / "scripts"))
        import install
        for slug in registry:
            try:
                selected = install.dependencies(registry, [slug])
                if slug in selected:
                    members = install.members(root / "skills" / slug, source=True)
                    if set(members) != set(registry[slug]["runtime"]):
                        errors.append(f"{slug} runtime files differ from allowlist")
            except (ValueError, KeyError, OSError) as exc:
                errors.append(f"{slug} runtime inventory: {exc}")
    if release and pending:
        errors.append("Release blocked while upstream jobs remain")
    return errors


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--release", action="store_true")
    errors = check(release=p.parse_args().release)
    for problem in errors:
        print("FAIL", problem)
    sys.exit(bool(errors))
