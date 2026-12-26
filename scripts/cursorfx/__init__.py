"""cursorfx: an animated, themed Windows pointer with a click-through effects layer.

The package has no dependency on Jarvis or Freefall. It needs Python 3.11+, Pillow and, on Windows,
ctypes only. Host applications drive it through `cursorfx.host.CursorHost` (a renderer subprocess)
and feed visual events with `CursorHost.send`.

Modules:
- core: drawing surface, primitives, effect registry and the manifest.
- themes: the 72 effects, 18 per theme.
- art: pointer artwork and .cur/.ani encoders.
- director: turns pointer samples and events into running effects.
- win32: ctypes wrappers. Everything Windows-specific lives there and is replaceable by fakes.
- cursor: system cursor replacement and restoration lifecycle.
- guard: the independent recovery helper process.
- renderer: the effects-layer process.
- host: the parent-side controller.
- preview: the local preview window.
"""

__version__ = "1.0.0"
