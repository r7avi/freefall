# Jarvis for Windows

Double-click **Jarvis** in the Freefall folder. This shortcut uses pythonw and opens a draggable orb. Opening the shortcut again brings back a hidden orb. **Jarvis.cmd** starts the same widget on a new checkout after setup.

## Controls

- **Drag the orb** to move it. Click its centre to interrupt speech and listen.
- **Click the tray icon**, right-click the orb or click its status label for the menu. Look under the Windows tray overflow arrow if the icon is hidden.
- **Settings** lets you choose a microphone, test or change the voice, turn on-demand screen access off or on, and turn **Listen without the wake word** off or on. These settings and the orb position are saved on this PC.
- **Open conversation** shows a separate text window with recent requests, replies and diagnostic messages. Close it to keep just the orb.
- **Return to ready** ends follow-up listening. **Mute microphone** closes the input stream. **Stop all tasks** cancels queued work and requests cancellation of active tasks.
- **Tasks** lists each queued or running task by number. Choose one to cancel only that task.
- **Settings > Remember preferences I ask for** turns optional memory on or off. It is off until you turn it on. **Saved preferences** lists what is saved and forgets one or all. **Show diagnostics** writes recent local timings and the microphone, voice, screen and memory status to the conversation window.
- **Exit Jarvis** quits the widget and its audio workers. Hiding the orb leaves the microphone and jobs in their existing states.

## Voice commands

Jarvis listens all the time by default (**JARVIS / LISTENING**). Just say what you want, with or without "Jarvis" first. Saying only **Jarvis** gets "Yes, boss?". Filler and noise on their own, such as "um", "okay", "yeah" or "thank you", are ignored unless you say "Jarvis" first. Anything else you or someone nearby says can be taken as a request, so use **Mute microphone** for privacy or turn off **Settings > Listen without the wake word**. Say **Jarvis, go to sleep** to need the wake word again until the next "Jarvis".

With **Listen without the wake word** off, Jarvis waits at **JARVIS / READY**: say **Jarvis**, **Hey Jarvis** or **Hello Jarvis**, and give the command in the same sentence or wait for "Yes, boss?". **LISTENING** accepts follow-ups without another wake word for two minutes after your last accepted request. Jarvis's own replies, echoes and noise do not extend the two minutes. Say **Jarvis** over a reply to interrupt it, then continue with your request. The interrupted reply is dropped. Results from other tasks wait until you finish speaking, then play. If the speakers are loud, a headset or the noise-cancelling microphone can help.

Chat replies are spoken sentence by sentence while DeepSeek is still writing. Links, code blocks and the model's internal ACTION lines are never read aloud. The full reply appears once in the conversation window.

During that two-minute window, nearby speech can also be interpreted as a command or sent to DeepSeek as chat text. Words spoken before "Jarvis," in the same sentence are dropped. Say **Jarvis, go to sleep** or **Thanks, that's all** to return to wake-word mode immediately. Use **Mute microphone** for privacy.

| Say | What happens |
| --- | --- |
| "Jarvis, open Chrome." | Brings the open Chrome window to the front, or launches Chrome when none is open. Edge works the same way. Notepad, Calculator and File Explorer launch locally. |
| "What time is it?" | Answers locally. |
| "Explain a Kubernetes pod." | Sends chat text to DeepSeek. |
| "What's on my screen?" | Sends one fresh screenshot and the question to DeepSeek. |
| "Open Chrome and search for Kubernetes." | Opens a Google search in Chrome. When Chrome is already open, the search opens in one new tab of that window, not a new window. Google receives the query. |
| "Control my screen, scroll down." | Starts a live Freefall desktop task. |
| "Click on images." / "Click the photo of the man in yellow." | A live desktop task looks at the screen and clicks what you describe. |
| "Now click the second one." | Within two minutes of a live task, the next one is told what the last one did. |
| "Draw an elephant." / "Open Paint and draw a cat." | DeepSeek plans and designs a line drawing from the words alone (no screenshot). Jarvis opens Paint, the desktop agent picks the Pencil, Jarvis finds the canvas in one screenshot that stays on this PC, and Freefall draws the curves with the mouse, four strokes at a time. Esc twice stops it. |
| "Look at my screen and click the first result." | A screen question that asks for an action becomes a live task. |
| "Minimise Notepad." / "Maximise Chrome." / "Restore Notepad." | Changes that window locally, then reads its state back before saying it is done. |
| "Snap Chrome to the left." / "Move it to the right." | Fills the left or right half of the window's monitor. |
| "Move Chrome to the other monitor." | Moves it to the left, right, main, other or numbered monitor (numbered left to right). |
| "Switch to Notepad." / "Bring up the calculator." | Brings an open window to the front, or opens the app if it is not running. |
| "Open Chrome." then "Move it to the left." then "Now open YouTube in it." | "It" means the app or window used earlier in this conversation. Jarvis asks when it is unsure. |
| "What are you working on?" | Lists queued and running tasks by number. |
| "Cancel the second task." / "Cancel task 3." | Cancels one task. Its late result is discarded. |
| "Actually, use Edge instead." | Changes a waiting search to Edge, or repeats a finished one in Edge. A running task is not changed. |
| "Jarvis, stop talking." | Interrupts speech. Plain "stop" over a reply does the same and leaves tasks running. |
| "Jarvis, stop all." | Cancels queued work and requests cancellation of active tasks. |
| "Jarvis, stop watching my screen." | Disables screen access and cancels queued and running screen tasks. Chat continues. |
| "Jarvis, mute mic." | Turns off the microphone. Use the menu to unmute. |

Conversation and desktop tasks run independently, and the newest request wins. A new desktop request stops the desktop task that is running and drops any that are waiting. A new question stops the reply still being written. A window change or page open that is already running finishes first, because it takes well under a second. Each task has a number. Window changes, launches and searches run without screenshots. A request Jarvis cannot match to a window, such as "move the mouse to the left", becomes a live desktop task as before. When a request is ambiguous, for example two Chrome windows for "move it left", Jarvis asks which one. Answer "the first one", "the second one" or a name. Press **Esc twice** to stop an active Freefall desktop task directly. Stopping cannot undo completed actions.

## Approvals

Jarvis asks before sending, deleting, paying, entering credentials and closing apps, windows or tabs. Say yes or no, or click. Clicking Yes on the card counts as the answer, not as you taking over the mouse. No answer within 60 seconds means no. An answer only counts if you began speaking after the question appeared. Jarvis's own voice, a "yes" inside its reply or a later task cannot approve anything. A WhatsApp approval covers one recipient and the exact message once. Say **Change the message to ...** or **Send it to ... instead** while the question is open, and Jarvis asks again about the new draft. The first approval no longer applies.

When DeepSeek hands a computer task back, Jarvis runs it only if you asked for something on the computer. A task that matches no local operation becomes a live desktop task, which looks at the screen to work out what to click. It refuses tasks that add sending, deleting, paying, credentials or closing you did not ask for. ACTION text inside quotes, screen content and web pages never starts a task.

## Animated cursor

While Jarvis runs, the Windows pointer becomes a themed, animated pointer, and a transparent effects layer animates your own mouse and Jarvis's actions. It is on by default with **Solar Comet**. Your choices, including Off, are saved in **runs/jarvis/widget.json**.

**Activation.** At launch Jarvis starts the effects process. That process starts a separate recovery helper, which records your current cursors. Only then are the arrow, text, link, busy, working-in-background, move, unavailable and four resize pointers replaced. Precision, help, pen and other special pointers stay native. The replacement lasts for this session only. Jarvis changes no registry value, cursor scheme, pointer speed or other Windows setting. Exiting Jarvis or turning the feature off restores your pointer at once.

**Themes.** Solar Comet (ivory spear, flame fins, glowing core), Rubber Tide (vermilion pointer with a hollow heel), Spiral Gale (leaf dart with three air vanes) and Violet Storm (dark crystal with a split shard). Each theme has 18 effects: idle, slow travel, fast sweep, sharp turn, sudden stop, button hover, press, release, double-click, right-click, scroll, drag, drop, typing burst, word boundary, search submit, button activation and verified completion. All 72 are listed in **scripts/cursorfx/manifest.json**.

**Controls.** Right-click the orb or click the tray icon, then **Cursor & Effects**: On/Off, themed pointer, the four themes, cursor size, trail length, effect strength, typing effects, reduced motion, pause in fullscreen apps, **Restore Windows Cursor**, **Preview effects** and **More options** (frame rate and the emergency shortcut). A theme change applies at once and does not interrupt tasks or speech.

**Emergency restore.** Press **Ctrl+Alt+Shift+C** (change it under **More options**; Jarvis checks that no other app holds it). The recovery helper handles the shortcut, so it works even if Jarvis or the effects process stops responding. The helper also restores your pointer if the effects process crashes, stalls for 5 seconds or is ended from Task Manager, including **End process tree**. From a terminal, run `.\Jarvis.cmd --restore-cursor`. Signing out of Windows always restores the cursors.

**What it observes.** Pointer position, mouse button and wheel transitions (Raw Input, delivered after the fact), and accessibility notifications for focus, caret position, value changes and button invocation. It never reads text, field values, key codes or the clipboard. A word boundary is "Space is held while the caret moved after an edit", and a search submit is "Enter held in a search field, followed by a focus or title change". Password, PIN, payment, credential and unidentified fields get no typing effects. Chrome, Edge and Firefox are not queried through accessibility, so typing and button effects in browsers appear only for Jarvis's own actions. Nothing is stored or sent anywhere.

**Jarvis's actions.** Clicks, wheel steps and typing that Freefall successfully posts play the same effects. Typed text is reduced to "a word boundary happened" before it leaves the executor's callback. A direct Google or YouTube search plays the submit effect at the orb. The completion effect plays only when Freefall verified a task or Windows confirmed a window change.

**Screenshots.** The effects layer is excluded from screen capture (WDA_EXCLUDEFROMCAPTURE), so Freefall's screenshots and vision feedback never contain it. Windows does not include the pointer in captures either.

**Pauses.** The themed pointer steps aside on the lock screen, UAC and other protected desktops, during sleep, in exclusive fullscreen apps (unless you turn that pause off) and with High Contrast on. Effects pause while an app hides or locks the pointer. If you choose a new cursor scheme in Windows Settings, Jarvis keeps your new scheme and continues with effects only.

**Fallback.** If the recovery helper cannot start or a pointer cannot be created, Jarvis keeps the Windows pointer and runs effects only. The menu shows **Status: Effects only (Windows pointer)** with the reason under **More options**.

**Without Jarvis.** Double-click **CursorFX** (on your Desktop or in the Freefall folder) or run **CursorFX.cmd**. It runs in the notification area with its own icon. Click the icon for the same menu, plus **Exit CursorFX**, which restores the Windows pointer. Its settings are saved in **%LOCALAPPDATA%\cursorfx\settings.json**. Run only one of the two: while the tray app runs, Jarvis leaves the cursor to it. `CursorFX.cmd --shortcut desktop` recreates the shortcuts.

**Preview.** **Preview effects** opens a local window. Choose any of the 72 effects by name, replay a whole theme, compare one effect across all four themes, run a demo path, or use the sandbox: a sample button, a drag chip and a dummy search box. The preview never moves your pointer, changes the system cursor, types into other apps or searches the web. Run it directly with `.\.venv\Scripts\pythonw.exe scripts\cursorfx\preview.py`.

**Testing.**

~~~powershell
.\.venv\Scripts\python.exe -m pytest tests\test_cursorfx.py tests\test_cursorfx_lifecycle.py tests\test_jarvis_cursor.py
.\.venv\Scripts\python.exe scripts\cursorfx\crashtest.py   # real helper processes in dry mode: no cursor changes
.\.venv\Scripts\python.exe scripts\cursorfx\bench.py       # frame cost, CPU, memory, input-to-effect delay
~~~

**Limitations.** The pointer stays rigid so its tip is exact. Stretch and squash are drawn by the effects layer behind it. Typing and button effects depend on apps reporting carets and invoke events. Many Win32 and UWP apps do, but browsers and some custom editors do not. Python draws the effects, so busy effects use roughly a third to a half of one CPU core while they play. Rendering sleeps when nothing is animating.

**Removal.** Turn **Animated cursor** off in the menu. To remove the feature, delete **scripts/cursorfx** and **scripts/jarvis_cursor.py** and the `jarvis_cursor` lines in **scripts/jarvis_widget.py**. Cached animated cursor files are under **%LOCALAPPDATA%\cursorfx** and can be deleted.

## Memory

Memory is off by default. Say **Turn on memory**, or use **Settings > Remember preferences I ask for**. Then Jarvis saves only what you ask it to remember.

| Say | What happens |
| --- | --- |
| "Remember that I prefer Edge for searches." | Google searches without a named browser open in Edge. |
| "Change my search browser to Chrome." | Replaces that preference. |
| "Remember that I like short answers." | Saves a short note on this PC. Notes are never sent to DeepSeek. |
| "What do you remember?" | Lists saved preferences with numbers. |
| "Forget the second one." / "Forget that I prefer Edge." | Removes one preference. |
| "Clear my memory." | Removes all of them. |
| "Turn off memory." | Stops using and saving preferences. Saved ones stay until you clear them. |

Jarvis never saves greetings, questions, screen content, audio, screenshots, messages, contacts, codes or passwords. Preferences are stored in **runs/jarvis/memory.json**, which Git ignores.

## Screen access

Screen access is enabled by default. There is no background capture loop. Chat, local commands, window changes, direct launches of the supported apps and simple Google searches do not capture the screen. Screen questions request a single image, and the conversation window notes when it is sent. Live desktop tasks can send multiple screenshots and task context to DeepSeek as Freefall checks the result of each step. More complex commands, including click, scroll and other desktop instructions, may start a live task automatically. Use **/screen** for a read-only question or **/live** for a desktop task in the conversation window.

Freefall can move the pointer and type. It still asks for approval on risky steps such as sending and deletion. Close sensitive windows before screen tasks. To prevent screenshots altogether, clear **Settings > Allow on-demand screen access**. Windows may block control of elevated apps. Task logs are under **runs/jarvis**.

## Local speech

Silero and faster-whisper recognise speech in English locally. Audio is processed in memory. Speech recognition may miss or mishear a command. A headset can help when loudspeakers overlap with your voice.

The default voice is **Kokoro-82M George** (bm_george, en-gb, speed 0.97). First launch downloads approximately 354 MB of model and voice data plus an isolated ONNX runtime under **.tools/kokoro**. The installer verifies the two model file sizes and SHA-256 hashes. Check progress under **Settings**. Choose **Test voice** when ready or **Retry voice** if setup fails. Replies stay available through **Open conversation** while speech is unavailable. The widget never swaps voices automatically.

Use **Settings** to switch between George and Piper English UK. Each voice has its own cache of five common phrases in **.tools/voice**. Other replies are synthesised on demand. The optional legacy console uses its own voice settings.

- [Kokoro-82M voice list](https://huggingface.co/hexgrad/Kokoro-82M/blob/main/VOICES.md), [Kokoro ONNX release](https://github.com/thewh1teagle/kokoro-onnx/releases/tag/model-files-v1.1) and [runtime](https://pypi.org/project/kokoro-onnx/0.6.1/).
- [Piper English UK voice](https://huggingface.co/rhasspy/piper-voices/blob/main/en/en_GB/northern_english_male/medium/MODEL_CARD) credits [OpenSLR 83](https://www.openslr.org/83/) under [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/).

The API key is encrypted for this Windows account with DPAPI in the Git-ignored **.env.jarvis.key** file. Rotate the test key when finished. For the previous push-to-talk console use **Jarvis.cmd --console** or **Jarvis.cmd --local** for Windows speech.

## Check the connection or change the key

~~~powershell
.\Jarvis.cmd --check
.\Jarvis.cmd --key
~~~

The first command sends a short text request to DeepSeek. A DNS error means the API host could not be reached. HTTP 401 indicates a rejected key. HTTP 402 indicates a balance issue. The second command prompts for a replacement key with hidden input.

## Check voice timing

~~~powershell
.\.venv\speech\Scripts\python.exe scripts\jarvis_bench.py
~~~

This renders test sentences with Kokoro George and streams the same audio into the local Whisper listener in real time. It uses no microphone, speaker, key or network. It prints the Kokoro cold start and render times, the time from the end of each command to its transcript, and how soon a spoken "Jarvis" is detected during playback. A real microphone and room add delay that it does not measure. Close Jarvis first so the two do not compete for CPU.

If the voice worker stops, Jarvis restarts the same voice once a minute. It never switches voices. If the microphone disappears, Jarvis falls back to the Windows default input and shows **MIC OFFLINE** while it retries.

## Rebuild on another Windows PC

This checkout is already configured. To reproduce the setup from a fresh clone with uv and network access, run these commands in the project folder.

~~~powershell
uv venv --python 3.13 .venv
uv pip install --python .venv\Scripts\python.exe --require-hashes -r scripts\brain-lock-windows.txt
uv pip install --python .venv\Scripts\python.exe -e ".[voice]"
uv venv --python 3.11 .venv\speech
uv pip install --python .venv\speech\Scripts\python.exe faster-whisper==1.2.1 edge-tts==7.2.7 av==17.0.0
.\.venv\speech\Scripts\python.exe -c "from faster_whisper import WhisperModel; WhisperModel('base', device='cpu', compute_type='int8')"
.\Jarvis.cmd --key
.\Jarvis.cmd
~~~

The speech interpreter uses separate dependencies so Freefall's pinned versions stay intact. The voice worker only loads a cached model. If the cache is removed, repeat the WhisperModel command.
