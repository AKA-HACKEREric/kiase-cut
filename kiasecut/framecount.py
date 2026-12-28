"""Which of a video file's pictures its frame k shows. What the preview's and an export's streams read (videoreader.py) and what a preview
proxy is made of (proxies.py) go by this one rule, so that the same moment shows the same picture whichever of them it comes from.

Frame k of a file with so many frames a second (its average rate) shows the last picture that begins before the middle of it, by the file's own
times. In a file of a constant rate that is its picture k. Where the rate varies (phones, screen recorders: uneven()) a picture may be shown
for many frames, and others are left out."""

HAIR_S = 0.00002
DRIFT = 0.5                      # frames: a rate that is said two ways is a constant one while the two come no further apart than this
AWAY = 0.3                       # ... and no picture further than this from its place at that rate (whole milliseconds are 0.06 of a 60th off)
UNLISTED = {"mpegts", "mpeg"}       # ffprobe's names of the containers (.ts, .m2ts; .mpg, .vob) that have no list of their key frames (unlisted())
LOOKED_AT = 60                   # pictures at the beginning of a file whose container does not count them (irregular())


def unlisted(container):
    """Whether a file of that container (ffprobe's format_name) says nowhere where its key frames are. Sent to a place in one (-ss), ffmpeg goes
    to the packet there, whatever it is, and gives no picture (of HEVC: a broken one) before the next key frame. It has to be sent to a
    key frame that is before the place (scrub.begin). And its times are not from the file's beginning on with -start_at_zero: of these alone
    ffmpeg takes for that the beginning of what it reads, the pictures without the sound that begins before them. So they are left as
    they are (-copyts alone), and `start`, where the file begins, is counted in here."""
    return container in UNLISTED


def counted(fps, first, start=0):
    """The ffmpeg filter that makes a file's pictures into frames first, first + 1, ... of fps, whatever place the file is read from.
    It goes by the file's own times (-copyts, -start_at_zero) and is given the pictures from the key frame on (-noaccurate_seek; INPUT):
    -ss drops every picture that begins before it, and the one to be
    shown there often does - by a third of a millisecond where an MKV's times, whole milliseconds, were copied into an MP4, by as long as it
    is shown where the rate varies. The stream then began with the next one, up to 16 frames too early.
    (ffmpeg rounds the start to the file's own unit of time, and with it the middles of all frames: in microseconds, and a hair early, a
    picture that begins in the very middle is the next frame's from every start.) start: the time the file itself begins at, in microseconds,
    where the times are left as they are (unlisted())."""
    return f"settb=1/1000000,fps={fps:.6f}:start_time={start / 1000000 + first / fps - HAIR_S:.6f}:eof_action=pass"


def before_middle(fps, first):
    """A source time in microseconds just before the middle of frame first: a stream that begins with a key frame shown at or before it has the
    picture of that frame, and of every one after it."""
    return (first + 0.49) * 1000000 / fps


INPUT = ["-noaccurate_seek", "-copyts", "-start_at_zero"]            # what counted() needs before -i ...
INPUT_UNLISTED = ["-noaccurate_seek", "-copyts"]                      # ... of an unlisted() file ...
CARD = ["-extra_hw_frames", "3"]                                    # ... and before that when a card decodes (it holds two pictures back, on the card)


def irregular(times, rate):
    """Whether pictures of a file that follow one another, which begin at times (seconds, in any order), are not a constant rate's. MKV and
    WebM say one rate only, whatever they hold. Of the first pictures alone (videoreader.info) it is not known how it goes on; that is
    found out in the background from all of them (scrub.varies)."""
    times = sorted(times)[:-4]                                      # (the last ones may wait for others before them: B frames)
    return any(abs((t - times[0]) * rate - i) > AWAY for i, t in enumerate(times))


def uneven(average, base, seconds):
    """Whether the rate varies: ffprobe's avg_frame_rate and r_frame_rate (the slowest rate all of the file's times fit) come more than DRIFT
    frames apart over its length (None: not known). Twice the average is an interlaced file's, which counts its fields."""
    if not average or not base:
        return False
    apart = min(abs(base - average), abs(base / 2 - average))
    return apart * seconds > DRIFT if seconds else apart > average / 1000
