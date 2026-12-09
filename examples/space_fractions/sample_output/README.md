# Space Fractions

A desktop learning game for sixth-grade students. Players answer fraction
questions on a space mission, pause/resume the mission, and receive score
feedback at the end. An administrator can update the question bank.

The implementation follows the architecture documents in `docs/spec.json`
(the converted `Architecture_Documentation.md` and `Architecture_View.md`).
Because this workspace requires a desktop application with no third-party
packages, the original cloud microservices design is adapted to local Python
components while preserving the component boundaries, use cases, and
diagram flows. See "Architecture mapping" below.

## Requirements

- Python 3.10+ (developed on Python 3.12)
- No third-party packages. The game uses only the standard library:
  `tkinter`, `json`, `pathlib`, `dataclasses`, `uuid`, and `secrets`.

## Run the game

```bash
python main.py
```

You will see an animated space intro, then the main menu.

## Run the tests

```bash
pytest -q
```

The test suite covers game logic, state transitions, JSON persistence,
component behaviour, admin authentication, performance, and every GUI screen
(hidden windows are built and closed).

## How to play

1. Enter a player name on the main menu.
2. Press **Play Game**.
3. Choose an answer and press **Submit Answer**.
4. Use **Pause Game** / **Resume Game** if you need a break.
5. Finish the mission to see your score and feedback.
6. Use **View Score** on the menu to see your last and best mission.

## Administrator use

- On the main menu press **Admin**.
- The default password is `space-admin`.
- Override it before starting the app:

  ```bash
  SPACE_FRACTIONS_ADMIN_PASSWORD='a-different-password' python main.py
  ```

The password is never displayed. The admin screen lets you add, edit, and
delete questions. Changes are saved to the local question bank.

## Runtime data

By default, runtime data is stored in `./data`:

- `data/questions.json` — the question bank (seeded on first run)
- `data/progress.json` — last and best score

Set `SPACE_FRACTIONS_DATA_DIR` to choose another directory:

```bash
SPACE_FRACTIONS_DATA_DIR=/tmp/space-fractions python main.py
```

These files are in `.gitignore`.

## Architecture mapping

The source document describes a web/cloud microservices system. This desktop
port keeps the same logical components as local Python objects and uses JSON
files instead of PostgreSQL/Redis. The user interface is Tkinter instead of a
browser front end.

### Requirement traceability

| Requirement | Implementation |
| --- | --- |
| FR-1 Play game | `spacefractions/game/game.py`, `spacefractions/components.py`, `spacefractions/app.py` (menu → game → score) |
| NFR-1 Performance | Local event-driven UI with no network hop; `tests/test_components.py::test_game_component_responds_quickly_to_answers` |
| ASR-1 Data durability | Atomic JSON writes in `spacefractions/repositories.py`; persistence tests in `tests/test_repositories.py` |
| ASR-2 Security | Constant-time admin password check (`secrets.compare_digest`) and masked password field; `tests/test_components.py`, `tests/test_ui.py` |

### Diagram traceability

| Diagram | Where it is implemented |
| --- | --- |
| UseCaseDiagram | Play Game (`GameScreen`), View Score (`ScoreScreen`), View Help (`HelpScreen`), Update Questions (`AdminScreen`) |
| ClassDiagram | `Question` (`game/question.py`), `Game` (`game/game.py`), `User` (`user/user.py`), `Admin` (`admin/admin.py`) |
| ObjectDiagram | Runtime objects: `app.user`, `app.current_game`, `Game.questions` |
| StateDiagram | `GameState` and `Game.pause/resume/game_over` in `game/game.py` |
| ActivityDiagram | `GameScreen._submit_answer` loops questions, then `ScoreScreen.show_result` displays score |
| SequenceDiagram1 | `GameScreen._submit_answer` → `GameComponent.submit_answer` → `Question.check_answer` → result shown |
| SequenceDiagram2 | `AdminScreen._add_question/_edit_question/_delete_question` → `AdminComponent` → `QuestionRepository` |
| CollaborationDiagram1 | Same Play Game scenario as SequenceDiagram1 |
| CollaborationDiagram2 | Same Update Questions scenario as SequenceDiagram2 |
| PackageDiagram | Directories `spacefractions/game`, `spacefractions/user`, `spacefractions/admin` |
| ComponentDiagram | `QuestionComponent`, `GameComponent`, `UserComponent`, `AdminComponent` in `spacefractions/components.py` |
| DeploymentDiagram / ContainerDiagram | Desktop adaptation: all nodes/containers run in one process; `main.py` starts the local `SpaceFractionsApp` |

### Adapted deliverables

The source document lists microservice artifacts. Their local equivalents:

| Original artifact | Local equivalent |
| --- | --- |
| `openapi.yaml` | `spacefractions/components.py` public methods |
| `internal.proto` | `GameComponent` ↔ `QuestionComponent` method contracts |
| `k8s/spacefractions-deployment.yaml` | `main.py` (single-process desktop deployment) |
| `sql/game_ddl.sql` | `spacefractions/repositories.py` JSON schemas |
| `traceability_matrix.csv` | Requirement/diagram tables in this README |

## Project layout

```text
main.py                         application entry point
spacefractions/
  app.py                        Tkinter screens and application controller
  components.py                 Game/Question/User/Admin components
  repositories.py               JSON persistence for questions and progress
  game/
    game.py                     Game state machine
    question.py                 Question model
    defaults.py                 starter fraction questions
  user/user.py                  User model
  admin/admin.py                Admin model
tests/                          pytest test suite
docs/spec.json                  source architecture specification
```
