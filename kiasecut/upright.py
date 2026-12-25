"""Which way up a picture or a video file is.

A phone held upright stores a landscape picture and says beside it how to turn it: a photo in its EXIF orientation, a video in its
display matrix. A turn is said here as the degrees (0, 90, 180, 270) the stored picture is turned clockwise to be upright, + MIRROR
when it is mirrored left to right first. Everything reads files the right way up: library.probe and videoreader.info give the size
they have then (and the turn itself), pictures are read by reader() / load(), videos by ffmpeg, which turns them.

(Up to file format 21 the turn was not looked at: a photo lay on its side, a video was squeezed into its landscape size. What
becomes of the clips of such projects: the second half of this file.)

A picture's name, as the renderers pass it round and keep what they made of it by, is its path - or named(path, True): its path
with a mark, for the picture as it is stored."""
import re

MIRROR = 360
AS_STORED = "\0as stored"
_QT_TURNS = {0: 0, 1: MIRROR, 2: MIRROR + 180, 3: 180, 4: 90, 5: MIRROR + 90, 6: MIRROR + 270, 7: 270}     # QImageIOHandler.Transformation


def on_its_side(turn):
    """Whether width and height change places."""
    return bool(turn) and turn % 180 == 90


def size(w, h, turn):
    """A stored size, the right way up (and the other way round)."""
    return (h, w) if on_its_side(turn) else (w, h)


# -- pictures ----------------------------------------------------------------------------------------------------------------------
def named(path, as_stored):
    return path + AS_STORED if as_stored else path


def path_of(name):
    return name.removesuffix(AS_STORED)


def reader(name):
    """A QImageReader that gives picture `name` upright (its size() is the stored one, as ever, and so is setScaledSize's)."""
    from PySide6.QtGui import QImageReader
    r = QImageReader(path_of(name))
    r.setAutoTransform(not name.endswith(AS_STORED))
    return r


def reader_turn(r):
    """The turn a QImageReader makes (0 when it makes none)."""
    return _QT_TURNS.get(r.transformation().value, 0) if r.autoTransform() else 0


def load(name):
    """Picture `name` as a QImage (a null one when it cannot be read)."""
    return reader(name).read()


def picture_turn(path):
    """The turn a picture file says (0: none, or it cannot be read)."""
    return reader_turn(reader(path))


def picture_size(name):
    """(width, height) of picture `name` as load() gives it, or None when it cannot be read."""
    r = reader(name)
    s = r.size()
    return size(s.width(), s.height(), reader_turn(r)) if s.isValid() else None


# -- videos ------------------------------------------------------------------------------------------------------------------------
PROBED = "stream_side_data=rotation,displaymatrix:stream_tags=rotate"      # what video_turn reads, for ffprobe's -show_entries


def video_turn(stream):
    """The turn a video stream says (ffprobe's JSON of it, with PROBED), as ffmpeg makes it; one that is no quarter turn is none."""
    angle, mirrored = None, False
    for d in stream.get("side_data_list") or ():
        if "rotation" in d:
            angle = -float(d["rotation"])
            m = [int(x) for x in re.findall(r"(?<![\w-])-?\d+(?!\w*:)", re.sub(r"\w+:", " ", d.get("displaymatrix") or ""))]
            mirrored = len(m) == 9 and m[0] * m[4] - m[1] * m[3] < 0
    if angle is None:                                    # (an ffprobe before 5.0 has only the tag, which is clockwise)
        try:
            angle = float((stream.get("tags") or {}).get("rotate") or 0)
        except ValueError:
            return 0
    if angle != angle:                                   # (not a number: a matrix that is all 0)
        return 0
    turn = round(angle / 90) * 90 % 360
    return turn + MIRROR if mirrored else turn


CARD_TURNS = {90: ",transpose=clock", 180: ",hflip,vflip", 270: ",transpose=cclock"}


def on_card(turn):
    """Whether a card may decode a video with this turn: its pictures are turned once they are back (after_card), which ffmpeg does
    not do by itself; a mirrored one is left to the CPU, where it does."""
    return not turn or turn in CARD_TURNS


def after_card(vf, turn):
    """The filters `vf`, which bring a decoded picture back from the card, and then turn it."""
    return vf + CARD_TURNS.get(turn, "")
