Write a command-line tool `wordstats.py` in the workspace.

`python wordstats.py FILE` prints exactly four lines:

```
lines: <number of lines>
words: <number of words>
chars: <number of characters>
top: <word> <count>, <word> <count>, <word> <count>
```

Rules:
- Read the file as UTF-8. `chars` counts every character of the file, newlines included.
- `lines` is the number of lines; a last line without a newline still counts; an empty file has 0 lines.
- A word is a run of letters a-z or A-Z, digits 0-9 and apostrophes ('). Words are compared in lowercase,
  so "The" and "the" are the same word.
- `top` lists the 3 most common words, most common first; equal counts are sorted alphabetically.
  If there are fewer than 3 distinct words, list the ones there are. For a file with no words print `top: (none)`.
- If FILE does not exist, print `error: FILE not found` (with the name given) to stderr and exit with code 2.

Also add pytest tests and a short README.md.
