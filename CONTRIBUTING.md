# Contributing

One person maintains this, on a best-effort basis.

- **A bug or a question:** [open an issue](https://github.com/lensmith-ai/design-lab/issues). Say what you did, what you expected, what you saw, your operating system, the Python version and the commit.
- **A security problem:** not in an issue; see [SECURITY.md](SECURITY.md).
- **A change:** for anything larger than a small fix, open an issue first. Keep a pull request to one thing and say how you checked it.

Run the tests before and after:

```
python3 -m unittest discover -s tests -v
```

Tests that need Node.js or Playwright are skipped with the reason when those are missing, so read the skip lines before calling a run complete.
