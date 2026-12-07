Build a small quiz desktop app with tkinter in `quiz.py`. The questions are in `questions.json`
(a list of {question, choices, answer}; answer is the index of the right choice).

Screens (only the current screen may be visible):
1. Menu: a label "Quiz Time" and a button "Start".
2. Question: a label "Question N of M", a label with the question text, and one button per choice
   whose text is the choice. Clicking a choice records the answer and shows the next question.
3. Result: a label "You scored X/M" and a button "Menu" that goes back to the Menu screen.
   Starting again from the Menu starts a new quiz with the score at 0.

`quiz.py` must define `build(root)`, which creates the whole app inside the given Tk root, and running
`python quiz.py` opens the app. Use plain tkinter or ttk widgets (Label, Button). Add pytest tests and a
short README.md.
