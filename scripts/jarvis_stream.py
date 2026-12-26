"""Cut a streamed reply into sentences that are safe to speak before the reply ends.

The chat model can answer with a control line (ACTION: ...). Text is held until each line is
classified, so a control line, a fenced code block or a half-received link is never spoken.
Cuts happen only at whitespace, so a token such as a key is never split across two pieces and
redaction sees it whole.
"""

import re

CONTROL = "action:"
INLINE = re.compile(r"\baction\s*:", re.I)
# A full stop after these is not the end of a sentence.
ABBREVIATIONS = {"mr", "mrs", "ms", "dr", "st", "jr", "sr", "vs", "e.g", "i.e", "approx", "fig", "inc", "ltd", "etc"}
END = re.compile(r"""(?<=[.!?])["')\]]*\s""")
SOFT = re.compile(r"[,;:\u2013\u2014]\s")


def control_line(text):
    """True when a whole reply is a control line, however it was spaced or cased."""
    return text.lstrip().lower().startswith(CONTROL)


class Speakable:
    """Feed provider deltas in, get speakable pieces out. Pure, so it is tested offline."""

    def __init__(self, first=36, longest=220, budget=600):
        self.buf = ""
        self.line_start = True  # the buffer begins a line that is not yet classified
        self.skip_line = False  # inside a control line: drop text up to the next newline
        self.in_code = False
        self.said_code = False
        self.pieces = 0
        self.spoken = 0
        self.first, self.longest, self.budget = first, longest, budget
        self.control = False  # the reply contained a control line
        self.done = False  # the speech budget ran out

    def feed(self, delta):
        self.buf += delta or ""
        return self._drain(final=False)

    def finish(self):
        return self._drain(final=True)

    def _emit(self, out, text):
        text = re.sub(r"\[([^\]\n]*)\]\([^)\s]*\)", r"\1", text)  # markdown link: keep the label
        text = re.sub(r"https?://\S+", "link on screen", text)
        text = " ".join(re.sub(r"[*#`_>|]", " ", text).split())
        if not text or not re.search(r"\w", text) or self.done:
            return
        if self.spoken + len(text) > self.budget and self.pieces:
            out.append("The rest is on screen.")
            self.done = True
            return
        self.spoken += len(text)
        self.pieces += 1
        out.append(text)

    def _drain(self, final):
        out = []
        while self.buf:
            if self.skip_line:
                cut = self.buf.find("\n")
                if cut < 0:
                    self.buf = ""
                    break
                self.buf, self.skip_line, self.line_start = self.buf[cut + 1 :], False, True
                continue
            if self.in_code:
                cut = self.buf.find("```")
                if cut < 0:
                    # Keep two characters in case the closing fence is split across deltas.
                    self.buf = "" if final else self.buf[-2:]
                    break
                self.buf, self.in_code = self.buf[cut + 3 :], False
                continue
            if self.line_start:
                head = self.buf.lstrip(" \t\r\n").lower()
                if not head:
                    if final:
                        self.buf = ""
                    break
                if head.startswith(CONTROL):
                    self.control = self.skip_line = True
                    continue
                if CONTROL.startswith(head) and not final:
                    break  # could still become a control line
                self.line_start = False
            newline = self.buf.find("\n")
            line = self.buf if newline < 0 else self.buf[:newline]
            fence = line.find("```")
            inline = INLINE.search(line)
            if inline and (fence < 0 or inline.start() < fence):
                # A control word inside a line: speak what came before, drop the rest of the line.
                self._sentences(out, line[: inline.start()], final=True)
                self.buf, self.control, self.skip_line = self.buf[inline.start() :], True, True
                continue
            if fence >= 0:
                self._sentences(out, line[:fence], final=True)
                self.buf, self.in_code = self.buf[fence + 3 :], True
                if not self.said_code:
                    self.said_code = True
                    self._emit(out, "The code is on screen.")
                continue
            if newline >= 0:
                self._sentences(out, line, final=True)
                self.buf, self.line_start = self.buf[newline + 1 :], True
                continue
            if not final and re.search(r"(?:`{1,2}|\b[Aa][Cc][Tt][Ii]?[Oo]?[Nn]?)$", self.buf):
                # A fence or a control word may be arriving: speak only the sentences before it.
                tail = re.search(r"(?:`{1,2}|\b[Aa][Cc][Tt][Ii]?[Oo]?[Nn]?)$", self.buf).start()
                rest = self._sentences(out, self.buf[:tail], final=False)
                self.buf = rest + self.buf[tail:]
                break
            self.buf = self._sentences(out, self.buf, final)
            break
        return out

    def _sentences(self, out, text, final):
        """Emit complete sentences from one line and return the unfinished remainder."""
        while text:
            cut = self._boundary(text)
            if cut is None:
                if final:
                    self._emit(out, text)
                    return ""
                return text
            self._emit(out, text[:cut])
            text = text[cut:].lstrip()
        return ""

    def _boundary(self, text):
        for match in END.finditer(text):
            before = text[: match.start()].rstrip("\"')]")
            word = re.search(r"([\w.]+)\.$", before)
            if word and (word[1].lower() in ABBREVIATIONS or re.fullmatch(r"[A-Z]|\d+", word[1])):
                if not (word[1].isdigit() and len(before) > len(word[1]) + 1):
                    continue  # "Dr." or "J." or a list number such as "1."
            if text[: match.start()].count("](") > text[: match.start()].count(")"):
                continue  # inside a markdown link
            return match.end()
        if not self.pieces and len(text) >= self.first:
            # Start speaking sooner: cut the first piece at a comma or dash once it is long enough.
            for match in SOFT.finditer(text):
                if match.start() >= self.first * 2 // 3 and "://" not in text[: match.end()]:
                    return match.end()
        if len(text) > self.longest:
            space = text.rfind(" ", 0, self.longest)
            if space > 0 and "://" not in text[text.rfind(" ", 0, space) + 1 : space]:
                return space + 1
        return None
