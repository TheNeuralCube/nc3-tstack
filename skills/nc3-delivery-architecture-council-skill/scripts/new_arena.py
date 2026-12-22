"""Create a fresh arena without touching a prior one."""
import argparse
from pathlib import Path
import shutil
import arena_rules


def create(destination):
    source = Path(__file__).resolve().parents[1] / "assets" / "arena"
    target = Path(destination).resolve()
    if target.is_relative_to(source.parents[1]) or any((p / "council-arena.json").exists()
                                                        for p in (target, *target.parents)):
        raise ValueError("Choose a new, separate arena outside the installed skill and existing arenas")
    if target.exists():
        raise ValueError(f"Destination already exists: {target}")
    config = arena_rules.load(source / "council-arena.json")
    arena_rules.check_question(source, config)
    target.mkdir(parents=True, exist_ok=False)
    for name in ("AGENTS.md", "README.md", "operator-decisions.md", "council-arena.json", "brief.md", "rubric.md"):
        shutil.copyfile(source / name, target / name)
    return target


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("destination")
    try:
        result = create(parser.parse_args().destination)
        print(f"ARENA_CREATED: {result}")
        print("Edit brief.md, rubric.md and council-arena.json before starting a round.")
    except (ValueError, OSError) as error:
        parser.exit(2, f"ERROR: {error}\n")
