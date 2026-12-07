from PySide6.QtGui import QImage

from mcsc_gui.ui.widgets.motd_editor import (
    MotdEditor,
    join_motd,
    parse_motd,
    render_motd,
)


def test_motd_title_description_round_trip():
    assert parse_motd("&aBreeze\\n&cPlay now") == ("&aBreeze", "&cPlay now")
    assert parse_motd("One line") == ("One line", "")
    assert join_motd("&aBreeze", "&cPlay now") == "§aBreeze\\n§cPlay now"
    assert join_motd("One line", "") == "One line"


def test_minecraft_colour_codes_render_as_colours():
    html = render_motd("&aGreen &cRed &r&lBold")
    assert "#55ff55" in html
    assert "#ff5555" in html
    assert "font-weight:700" in html
    assert "<script" not in html
    assert "&lt;" not in html  # no raw angle brackets leak from the source text


def test_editor_preview_updates_and_icon_is_saved_as_64px(qtbot, tmp_path):
    source = tmp_path / "icon.png"
    image = QImage(128, 32, QImage.Format.Format_ARGB32)
    image.fill(0xFF00AA00)
    assert image.save(str(source), "PNG")

    editor = MotdEditor()
    qtbot.addWidget(editor)
    editor.set_value("&aBreeze\\n&cJoin us", server_dir=tmp_path)
    assert editor.title_edit.text() == "&aBreeze"
    assert editor.description_edit.text() == "&cJoin us"
    assert editor.value() == "§aBreeze\\n§cJoin us"
    assert "#55ff55" in editor.preview_card.text()

    editor.title_edit.setText("&bNew title")
    assert "#55ffff" in editor.preview_card.text()

    editor.set_icon_path(source)
    editor.save_icon()
    saved = QImage(str(tmp_path / "server-icon.png"))
    assert saved.size().width() == 64 and saved.size().height() == 64
