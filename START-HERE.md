# Start here: build Roofmetry with VS Code and Claude Code

You give Claude Code one small module at a time. After each one you try it, and only then go on.

## Part A: Get ready once

You already have PostgreSQL, Python and VS Code, so do not install them again. You need a paid Claude plan (Pro or higher) or a Claude Console account.

### Check what you have

Open VS Code, choose **Terminal > New Terminal**, and type these one by one:

```
python --version
git --version
node --version
uv --version
```

| Program | What you need | If it is missing |
|---|---|---|
| Python | 3.12 or newer | Leave an older one as it is. uv adds a newer one beside it |
| Git | Any recent version | git-scm.com |
| Node.js | The LTS version | nodejs.org |
| uv | Any recent version | Windows: `winget install --id=astral-sh.uv -e`. Mac: `curl -LsSf https://astral.sh/uv/install.sh \| sh` |
| PostgreSQL | 16 or newer. 15 works, older does not | Run `SELECT version();` in pgAdmin to see it |

After installing something, close VS Code and open it again.

Then go to **Extensions** in VS Code, search for **Claude Code** and install the one published by **Anthropic**.

You do not need Docker now. It comes at the very end, in module API-39.

### Create the database

Use the PostgreSQL you already have. You need the password of its user `postgres`.

- **Windows:** open **pgAdmin**. Open the server with your password, click the database `postgres`, and choose **Tools > Query Tool**.
- **Mac:** use pgAdmin in the same way, or type `psql postgres` in the terminal.

Run these two lines **one at a time**. Replace `choose-a-password` in the first line. Use only letters and numbers, because it goes into a web-style address later.

```
CREATE ROLE roof LOGIN CREATEDB PASSWORD 'choose-a-password';
```

```
CREATE DATABASE roof OWNER roof;
```

## Part B: Prepare the folder

1. Make a folder `roof-project`. Unpack this download into it, so you have `roof-project/roof-app`.
2. Unpack your old code beside it as `roof-project/roof-platform`. Claude Code only reads it.
3. In VS Code choose **File > Open Folder** and open **`roof-app`**, not `roof-project`.
4. In `roof-app`, make a new file named `.env` with this one line and your password in it:

```
DATABASE_URL=postgresql+psycopg://roof:choose-a-password@localhost:5432/roof
```

This file stays on your computer. Git ignores it. If your PostgreSQL uses another port than 5432, change it here.

5. In the VS Code terminal type:

```
git init
git add .
git commit -m "Plan and mockups"
```

If git asks who you are, set your name and email with the two commands it shows, then commit again.

6. Open any file, click the orange Claude icon at the top right, and sign in.

## Part C: The same routine for every module

1. Start a new conversation: press `Ctrl+Shift+P` (Mac: `Cmd+Shift+P`) and choose **Claude Code: Open in New Tab**. A fresh one for each module keeps Claude Code focused.
2. Click the mode name at the bottom of the prompt box, such as **Auto**, and choose **Plan**. It then shows a plan before it changes anything.
3. Paste the prompt for the module from Part D.
4. Read the plan. If it is fine, accept it. If not, say what to change.
5. When it is done, try it yourself as it explains.
6. If something is wrong, describe what you did, what you expected and what you saw. Paste the error or a screenshot into the same conversation.
7. Go on only when it works and it is committed to git.

Claude Code may ask to read `../roof-platform`. Allow it. Do not allow changes there.

## Part D: The prompts, in order

**The easy way:** use this same prompt every time. It finds the next module by itself:

```
Read START-HERE.md and docs/PROGRESS.md (if it exists).
Find the next module in the build order that is not done yet.
Build only that one module from its file in docs/prompts.
Show me your plan first. Test every point under "Done when",
update docs/PROGRESS.md, tell me how to try it myself,
then commit and stop.
```

**Or step by step:** `ALL-PROMPTS.md` has a ready prompt for each of the 84 steps.

**Or by name:** paste this and replace the module and the file name:

```
Read docs/prompts/01-database.md and build only DB-1.
Show me your plan first. Test every point under "Done when",
tell me how to try it myself, then commit.
```

DB modules are in `01-database.md`, API modules in `02-backend-api.md`, and UI modules in `03-react-ui.md`.

Build all database modules first, then the backend API, then the UI.

| Order | Module | What it gives |
|---|---|---|
| **Phase 1: database** | | |
| 1 | DB-1 | Database connection and the first table |
| 2 | DB-2 | Projects and images |
| 3 | DB-3 | The drawn roof |
| 4 | DB-4 | Confirmed measurements that cannot be changed |
| 5 | DB-6 | Address and several photos |
| 6 | DB-5 | Accounts |
| **Phase 2: backend API** | | |
| 7 | API-1 | The backend starts and answers |
| 8 | API-2 | Projects and upload |
| 9 | API-3 | Showing and brightening the image |
| 10 | API-4 | Scale and areas |
| 11 | API-5 | Ridges, hips, valleys, eaves and rakes |
| 12 | API-6 | Saving the drawing |
| 13 | API-7 | Finding shadowed and hidden borders |
| 14 | API-8 | Confirming a measurement |
| 15 | API-10 | Address search and buildings |
| 16 | API-11 | Collecting the free photos |
| 17 | API-12 | Picking the clearest photo |
| 18 | API-13 | Roof heights and pitch |
| 19 | API-14 | The automatic drawing |
| 20 | API-9 | Accounts |
| **Phase 3: UI** | | |
| 21 | UI-1 | The first page in the browser |
| 22 | UI-9 | Sign up and sign in |
| 23 | UI-2 | Project list and upload |
| 24 | UI-3 | Zoom, move and brighten the photo |
| 25 | UI-4 | Set the scale |
| 26 | UI-5 | Draw and correct the roof |
| 27 | UI-6 | Pitch |
| 28 | UI-7 | Decide on hidden borders |
| 29 | UI-8 | Results and confirming |
| 30 | UI-10 | Find by address |
| 31 | UI-11 | Choose the photo |
| 32 | UI-12 | Check the automatic drawing |

**What you can try in each phase**

- **Database:** open the database `roof` in pgAdmin and look at the new tables. Claude Code shows you the test results.
- **Backend API:** start the backend and open `http://localhost:8000/docs`. There you can try every endpoint without a UI.
- **UI:** open the app in the browser and use it like a customer.

**Stop after UI-8 and test.** Measure 5 to 10 roofs whose real sizes you know, some with trees and shadows. Write down the differences. If the borders are not good enough there, fix that before you go on.

Phases 4 to 7 work the same way. Their table is at the top of `04-database-more.md`, and the modules are in files 04, 05 and 06.

## Useful prompts

**Start the app**
```
Check that PostgreSQL is running, start the backend and the UI,
and tell me which address to open.
```

**Something is broken**
```
I did: …
I expected: …
I saw: …
Find the cause first and explain it. Then fix it and add a test.
```

**Continue on another day**
```
Read docs/PROGRESS.md and tell me what is done and which module is next.
Do not build anything yet.
```

**Check after each step**
```
Run all tests. Then compare the finished modules with their "Done when"
points and list anything that is missing. Do not change anything yet.
```
