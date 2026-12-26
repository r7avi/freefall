"""Optional local preference memory. Off until the user turns it on. Nothing here leaves the PC.

Only an explicit "remember ..." request saves anything. Greetings, questions, screen content,
messages and transcripts are never mined for facts. Entries are short, structured and stored in
the Git-ignored runs folder. Saved notes are never sent to the chat model.
"""

import json
import re
from datetime import date
from pathlib import Path

from freefall.redact import redact

BROWSERS = {"chrome": "Chrome", "google chrome": "Chrome", "edge": "Edge", "microsoft edge": "Edge"}
# Credentials, codes, contact details, clipboard and screen content are never saved.
SENSITIVE = re.compile(
    r"\b(?:passwords?|passcodes?|pins?|otp|codes?|credentials?|logins?|keys?|tokens?|secrets?|card|cvv|"
    r"account (?:number|no)|bank|ssn|social security|aadhaar|pan number|clipboard|screen|screenshot|"
    r"message(?:s|d)?|said|texted|e-?mail(?:ed)?|address|phone|number)\b",
    re.I,
)
POLITE = r"^(?:(?:hey |ok |okay )?jarvis[, ]+)?(?:please[, ]+)?(?:(?:can|could|would) you (?:please )?)?"
FORGET_ALL = re.compile(
    POLITE + r"(?:forget everything|forget all(?: (?:my )?(?:preferences|memories|memory))?|"
    r"clear (?:all )?(?:my )?(?:memory|memories|preferences|saved preferences)|delete (?:all )?(?:my )?memories)[.!]*$",
    re.I,
)
LIST = re.compile(
    POLITE + r"(?:what do you remember(?: about me)?|what have you (?:saved|remembered)|"
    r"list (?:my )?(?:memories|preferences|saved preferences)|show (?:my )?(?:memories|preferences|saved preferences))"
    r"[?.!]*$",
    re.I,
)
SWITCH = re.compile(
    POLITE + r"(?:turn|switch) (on|off) (?:the )?memory[.!]*$|" + POLITE + r"(enable|disable) memory[.!]*$", re.I
)
REMEMBER = re.compile(POLITE + r"remember (?:that )?(?P<what>.+?)[.!]*$", re.I)
FORGET = re.compile(POLITE + r"forget (?:that |about |the )?(?P<what>.+?)[.!]*$", re.I)
CHANGE = re.compile(
    POLITE
    + r"(?:change|set|update) my (?:search(?:es)?|search browser|browser)(?: preference)? to (?P<browser>[\w ]+?)[.!]*$",
    re.I,
)
SEARCH_PREF = re.compile(
    r"(?:i (?:prefer|like|want|use)|use|always use) (?P<browser>(?:google |microsoft )?(?:chrome|edge))"
    r"(?: browser)? (?:for|when) (?:web |google |my |)(?:search(?:es|ing)?|googling|looking things up)",
    re.I,
)
ORDINAL = {"first": 1, "one": 1, "1": 1, "second": 2, "two": 2, "2": 2, "third": 3, "three": 3, "3": 3}


class Memory:
    def __init__(self, path: Path, enabled=False):
        self.path = Path(path)
        self.enabled = enabled
        self.items = []
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            self.items = [i for i in data.get("items", []) if isinstance(i, dict) and isinstance(i.get("text"), str)]
        except (OSError, ValueError, AttributeError):
            pass

    def save(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps({"version": 1, "items": self.items}, indent=1), encoding="utf-8")
        tmp.replace(self.path)

    def preference(self, key):
        """A saved structured preference, only while memory is on."""
        if not self.enabled:
            return None
        return next((i["value"] for i in self.items if i.get("key") == key), None)

    def describe(self):
        if not self.items:
            return "I haven't saved any preferences."
        listed = "; ".join(f"{n}, {i['text']}" for n, i in enumerate(self.items, 1))
        return f"I remember {len(self.items)}: {listed}."

    def _put(self, key, value, text):
        self.items = [i for i in self.items if key is None or i.get("key") != key]
        self.items.append({"key": key, "value": value, "text": text, "saved": date.today().isoformat()})
        del self.items[:-30]
        self.save()

    def handle(self, text):
        """A reply when text is an explicit memory request, otherwise None."""
        text = " ".join(text.strip().split())
        if m := SWITCH.match(text):
            on = (m[1] or m[2]).lower() in {"on", "enable"}
            self.enabled = on
            if on:
                return "Memory is on. I'll save only what you ask me to remember, on this PC."
            return "Memory is off. Saved preferences stay until you clear them."
        if LIST.match(text):
            return self.describe() + ("" if self.enabled else " Memory is off.")
        if FORGET_ALL.match(text):
            count = len(self.items)
            self.items = []
            self.save()
            return f"Cleared {count} saved preference{'s' if count != 1 else ''}."
        if m := CHANGE.match(text):
            return self._remember_browser(m["browser"])
        if m := REMEMBER.match(text):
            return self.remember(m["what"])
        if (m := FORGET.match(text)) and self.items:
            return self.forget(m["what"])
        return None

    def _remember_browser(self, name):
        browser = BROWSERS.get(name.lower().strip())
        if browser is None:
            return "I can use Chrome or Edge for searches."
        if not self.enabled:
            return "Memory is off. Say turn on memory first, or use Settings."
        self._put("search_browser", browser, f"you prefer {browser} for searches")
        return f"Noted. I'll search in {browser}."

    def remember(self, what):
        what = what.strip(" .!?\"'")
        if re.match(r"(?:to|that i need to|me to)\b", what, re.I):
            return "I can save preferences, not reminders."
        if m := SEARCH_PREF.search(what):
            return self._remember_browser(m["browser"].lower().replace("microsoft ", "").replace("google ", ""))
        if not self.enabled:
            return "Memory is off. Say turn on memory first, or use Settings."
        if (
            SENSITIVE.search(what)
            or redact(what) != what
            or re.search(r"\d{4,}|@|https?:", what)
            or len(what) > 120
            or len(what.split()) < 3
        ):
            return "I won't save that. I keep only short preferences, never codes, contacts or messages."
        if not re.match(r"(?:i |my |i'm |call me )", what, re.I):
            return "I only save your own preferences, such as I prefer Edge for searches."
        note = re.sub(
            r"^i\b",
            "you",
            re.sub(r"^my\b", "your", re.sub(r"^i'm\b", "you're", what, flags=re.I), flags=re.I),
            flags=re.I,
        )
        self._put(None, None, note)
        return f"Noted: {note}."

    def forget(self, what):
        what = what.strip(" .!?").lower()
        if what in {"it", "that", "this", "about it"}:
            return None  # "forget it" cancels a question; it is not a memory request
        what = re.sub(r"^(?:memory|preference|number|item) ", "", what)
        what = re.sub(r"^(?:the )?(\w+)(?: one| memory| preference)?$", r"\1", what)
        if what in ORDINAL:
            n = ORDINAL[what]
            if n > len(self.items):
                return f"I only have {len(self.items)} saved."
            removed = self.items.pop(n - 1)
        else:
            words = set(re.findall(r"[a-z]+", what)) - {"i", "my", "you", "your", "that", "the", "for", "prefer", "a"}
            matches = [i for i in self.items if words and words <= set(re.findall(r"[a-z]+", i["text"].lower()))]
            if not matches:
                return None if not words else "I don't have that saved."
            if len(matches) > 1:
                return "Which one? " + self.describe()
            removed = matches[0]
            self.items.remove(removed)
        self.save()
        return f"Forgotten: {removed['text']}."
