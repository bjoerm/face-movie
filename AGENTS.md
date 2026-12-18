# Repository Guidelines for Agents

- **Language:** Use **English** for all code, identifiers, comments, docstrings, commit messages, and documentation (including `README.md` and configuration comments).
- **Package & Tooling:** Manage dependencies and run commands via `uv` (e.g., `uv run pytest`, `uv run face-movie`, `uv run ruff check`).
- **Privacy & Integrity:** Process all photos and face metadata strictly locally; never modify original input files or their metadata.
- For testing you can set `name = "Jennifer Aniston"` under `[person]` in the config.toml and test on the folder tests\sample_images.
- **Privacy:** You will come across persons' names I write into the config.toml or you find them in a Digikam database or in the metadata of an image. Do not write those names into Markdown files or the code. Use either "Jennifer Aniston" as example - or use pseudoynms like "person 1", if you need to even write that. E.g. when describe what you find in the Digikam database.