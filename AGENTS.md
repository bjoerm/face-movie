# Repository Guidelines for Agents

## General
- **Language:** Use **English** for all code, identifiers, comments, docstrings, commit messages, and documentation (including `README.md` and configuration comments).
- **Package & Tooling:** Manage dependencies and run commands via `uv` (e.g., `uv run pytest`, `uv run face-movie`, `uv run ruff check`).
- **Privacy & Integrity:** Process all photos and face metadata strictly locally; never modify original input files or their metadata.
- For testing you can set `name = "Jennifer Aniston"` under `[person]` in the config.toml and test on the folder tests\sample_images.
- **Privacy:** You will come across persons' names I write into the config.toml or you find them in a Digikam database or in the metadata of an image. Do not write those names into Markdown files or the code. Use either "Jennifer Aniston" as example - or use pseudoynms like "person 1", if you need to even write that. E.g. when describe what you find in the Digikam database.
- Create a `PLAN_[...].md` file that outlines your solution approach and the steps before solving a task. Put that file in the folder `agent_plans (possibly outdated)`.


## Architectural Decisions Records (ADR) (`DECISIONS.md`)
- **Before acting:** Read `DECISIONS.md` before proposing structural changes, adding dependencies, or changing patterns. Do not re-litigate `accepted` decisions unless explicitly instructed. The `DECISIONS.md` also has more details on what to do, when deciding or overturning a previous decision.
