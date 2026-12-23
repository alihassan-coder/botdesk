"""PDFs for tests."""


def a_pdf(*pages: str) -> bytes:
    """A small real PDF with one line of text per page."""
    streams = [f"BT /F1 18 Tf 72 720 Td ({text}) Tj ET".encode() for text in pages]
    return _pdf([(b"", stream) for stream in streams])


def packed_pdf(stream: bytes, pages: int = 1) -> bytes:
    """A PDF whose pages all draw with this compressed stream."""
    return _pdf([(b"/Filter /FlateDecode ", stream)] * pages)


def _pdf(pages: list[tuple[bytes, bytes]]) -> bytes:
    objects = [b"<< /Type /Catalog /Pages 2 0 R >>"]
    kids = b" ".join(b"%d 0 R" % (3 + 2 * n) for n in range(len(pages)))
    objects.append(b"<< /Type /Pages /Kids [%s] /Count %d >>" % (kids, len(pages)))
    font = 3 + 2 * len(pages)
    for n, (packed, stream) in enumerate(pages):
        objects.append(
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents %d 0 R "
            b"/Resources << /Font << /F1 %d 0 R >> >> >>" % (4 + 2 * n, font)
        )
        objects.append(b"<< %s/Length %d >>\nstream\n%s\nendstream" % (packed, len(stream), stream))
    objects.append(_FONT)
    return _file(objects)


def redrawn_pdf(stream: bytes, times: int) -> bytes:
    """A PDF whose one page draws the same part this many times."""
    page = b"/Again Do\n" * times
    return _file(
        [
            b"<< /Type /Catalog /Pages 2 0 R >>",
            b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R "
            b"/Resources << /XObject << /Again 5 0 R >> >> >>",
            b"<< /Length %d >>\nstream\n%s\nendstream" % (len(page), page),
            b"<< /Type /XObject /Subtype /Form /BBox [0 0 612 792] /Resources << /Font << /F1 6 0 R >> >> "
            b"/Length %d >>\nstream\n%s\nendstream" % (len(stream), stream),
            _FONT,
        ]
    )


_FONT = b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"


def _file(objects: list[bytes]) -> bytes:
    out, offsets = b"%PDF-1.4\n", []
    for number, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out += b"%d 0 obj\n%s\nendobj\n" % (number, body)
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1)
    out += b"".join(b"%010d 00000 n \n" % offset for offset in offsets)
    return out + b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objects) + 1, xref)
