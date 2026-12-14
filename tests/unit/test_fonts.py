from tailrd.render.fonts import (
    DOC_FONT_CHOICES,
    REQUIRED_GLYPHS,
    document_faces,
    licence_present,
    missing_glyphs,
)


def test_document_fonts_resolve_and_cover_german() -> None:
    assert len(DOC_FONT_CHOICES) >= 5
    for family, _label in DOC_FONT_CHOICES:
        faces = document_faces(family)
        assert len(faces) == 4
        for face in faces:
            assert face.path.is_file(), face.path
            assert missing_glyphs(face.path) == "", (
                f"{face.path.name} lacks glyphs from {REQUIRED_GLYPHS}"
            )


def test_licences_present() -> None:
    assert licence_present("Source Sans 3")
    assert licence_present("IBM Plex")
    assert licence_present("Barlow")
