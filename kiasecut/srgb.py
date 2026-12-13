"""Pictures in sRGB (色彩管理): every picture a project shows - a picture clip, a shape's picture fill, a built-in shape's picture,
the thumbnails of the lists - goes through to_srgb, so the same file looks the same wherever it is shown."""


_SRGB = []


def to_srgb(im):
    """Picture im in sRGB: one whose file carries another colour profile (a Display P3 photo, Adobe RGB...) converted, so it
    is not drawn too dull or too loud (KiaseDesign's 色彩管理: everything is sRGB); one in sRGB, or with no profile (taken
    as sRGB), as it is."""
    cs = im.colorSpace()
    if not cs.isValid():
        return im
    if not _SRGB:
        from PySide6.QtGui import QColorSpace
        _SRGB.append(QColorSpace(QColorSpace.SRgb))
    srgb = _SRGB[0]
    if cs == srgb or (cs.primaries() == srgb.primaries() and cs.transferFunction() == srgb.transferFunction()):
        return im
    out = im.convertedToColorSpace(srgb)
    return out if not out.isNull() else im
