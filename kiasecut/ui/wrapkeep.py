"""The Python side of the widgets Qt makes itself, kept for as long as the widget is there.

A combo box's list, a tree's header, every scroll bar and viewport is made by Qt: Python has an object for one only from the moment it
is asked about. The helpers put on such a widget (its Glide, its Thumb) are Python objects that belong to it, so the two hold each other
and nothing else holds them: Python's collector takes both while the widget lives on. Then the wheel no longer glides there - and worse,
Shiboken marks everything known under that object as deleted, the scroll bar just being given its thumb too ("Internal C++ object
(QScrollBar) already deleted"), which ended in a crash when the collector ran while the style was put on.
"""
import shiboken6
from PySide6.QtWidgets import QWidget

_kept = {}                    # address of the widget -> its Python object


def keep(widget):
    """Hold the Python object of a widget Qt made until the widget is destroyed. (One the program made is left alone: it may hold a
    whole window, which would then never go. Nor is the widget around it looked up: Qt may still be making that one, and Python
    would know it as a plain scroll area for good; it comes here itself.)"""
    if isinstance(widget, QWidget) and not shiboken6.createdByPython(widget):
        at = shiboken6.getCppPointer(widget)[0]
        if _kept.get(at) is not widget:
            _kept[at] = widget
            widget.destroyed.connect(lambda *_: _kept.pop(at, None))
