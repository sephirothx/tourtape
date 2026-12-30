# Tourtape agent instructions

A hobby project with one operator, Stefano. Keep solutions small and practical.

- Read `GLOSSARY.md` and `docs/design.md` before you propose or change anything, and use the glossary's terms in code, issues and tests.
- Work on a branch, not on `main`. Name it for the change (`feature/`, `fix/`, `docs/`, `chore/`), never for the tool that made it.
- Commit, push and open pull requests only when Stefano asks. Never merge without approval for that pull request.
- When users will notice a change, add a line under `## Unreleased` in `CHANGELOG.md`, in the same pull request.
- Merging a new `__version__` makes a public release (see `CONTRIBUTING.md`). Change the number only when Stefano asks for a release, in a pull request with nothing else in it.
- Titles are one imperative sentence. No AI attribution in commits or pull requests.
- Never commit or print API keys, tokens or passwords. Sample data must not contain real addresses or accounts.
- Tests must not call setlist.fm, Plex or Lidarr. Use recorded or made-up responses.
- The README shows the page of a tour. After any change that could alter how it looks (its template, the sidebar, shared styles, colours, fonts, icons, wording), run `.venv/bin/python -m tests.readme_pictures`, look at the result, and put changed pictures in the same pull request.

## Agent skills

### Issue tracker

GitHub Issues in this repository, through `gh`. See `docs/agents/issue-tracker.md`.

### Triage labels

The five default roles. See `docs/agents/triage-labels.md`.

### Domain docs

Single-context: `GLOSSARY.md` and `docs/adr/` at the root. See `docs/agents/domain.md`.
