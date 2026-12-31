---
version: "0.1.2"
level: copilot
processes:
  design: assist
  implementation: copilot
  testing: copilot
  documentation: copilot
  review: copilot
  deployment: copilot
---

# How AI was used

This file follows the format of [AI-DECLARATION.md](https://ai-declaration.md/en/0.1.2), which explains the levels above.

## Notes

The idea for Tourtape is entirely mine. I make it alone, with a lot of help from Claude, an AI by Anthropic.

- **Design:** I decide what Tourtape does and how it behaves. AI assists: it researches, suggests options and fills in small details. The decisions are in the [agreed design](docs/design.md).
- **Code, tests, documentation and release setup:** mostly written by AI, following my instructions.
- **Review:** AI reviews the code. I check every change myself, but I don't read every line of code.
- **Before a change is merged:** it must pass the automatic tests, and I approve it.

Found a mistake? Please open an [issue](https://github.com/sephirothx/tourtape/issues). For security problems, see [Security](SECURITY.md).
