# Jarvis for Windows

Double-click **Jarvis** in the Freefall folder. This shortcut uses pythonw and opens a draggable orb. Opening the shortcut again brings back a hidden orb. **Jarvis.cmd** starts the same widget on a new checkout after setup.

## Controls

- **Drag the orb** to move it. Click its centre to interrupt speech and listen.
- **Click the tray icon**, right-click the orb or click its status label for the menu. Look under the Windows tray overflow arrow if the icon is hidden.
- **Settings** lets you choose a microphone, test or change the voice and turn on-demand screen access off or on. These settings and the orb position are saved on this PC.
- **Open conversation** shows a separate text window with recent requests, replies and diagnostic messages. Close it to keep just the orb.
- **Return to ready** ends follow-up listening. **Mute microphone** closes the input stream. **Stop all tasks** cancels queued work and requests cancellation of active tasks.
- **Exit Jarvis** quits the widget and its audio workers. Hiding the orb leaves the microphone and jobs in their existing states.

## Voice commands

At **JARVIS / READY**, say **Jarvis**, **Hey Jarvis** or **Hello Jarvis**. Give the command in the same sentence or wait for "Yes, sir?" **LISTENING** accepts follow-ups without another wake word for two minutes after each accepted request. Say **Jarvis** over a reply to interrupt it, then continue with your request. If the speakers are loud, a headset or the noise-cancelling microphone can help.

During that two-minute window, nearby speech can also be interpreted as a command or sent to DeepSeek as chat text. Say **Jarvis, go to sleep** to return to wake-word mode immediately. Use **Mute microphone** for privacy.

| Say | What happens |
| --- | --- |
| "Jarvis, open Chrome." | Launches Chrome locally. Notepad, Calculator, Edge and File Explorer also launch locally. |
| "What time is it?" | Answers locally. |
| "Explain a Kubernetes pod." | Sends chat text to DeepSeek. |
| "What's on my screen?" | Sends one fresh screenshot and the question to DeepSeek. |
| "Open Chrome and search for Kubernetes." | Opens a Google search URL in Chrome. Google receives the query. |
| "Control my screen, scroll down." | Starts a live Freefall desktop task. |
| "Jarvis, stop talking." | Interrupts speech. |
| "Jarvis, stop all." | Cancels queued work and requests cancellation of active tasks. |
| "Jarvis, stop watching my screen." | Disables screen access and stops pending work. |
| "Jarvis, mute mic." | Turns off the microphone. Use the menu to unmute. |

Conversation and desktop tasks run independently. Requests of each kind run in order. To correct a running task, stop it and issue a new instruction. Press **Esc twice** to stop an active Freefall desktop task directly. Stopping cannot undo completed actions.

## Screen access

Screen access is enabled by default. There is no background capture loop. Chat, local commands, direct launches of the supported apps and simple Google searches do not capture the screen. Screen questions request a single image. Live desktop tasks can send multiple screenshots and task context to DeepSeek as Freefall checks the result of each step. More complex commands, including click, scroll and other desktop instructions, may start a live task automatically. Use **/screen** for a read-only question or **/live** for a desktop task in the conversation window.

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
