"""Tests for the native stage monitor's content and screen selection."""
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from PySide6 import QtCore

from openlp.core.ui.nativestage import NativeStage, screen_key, stage_lyrics


def make_song():
    return SimpleNamespace(name='songs', title='Example', is_text=lambda: True,
                           display_slides=[{'text': 'First line', 'verse': 'V1'},
                                           {'text': 'Second line', 'verse': 'V2'}],
                           rendered_slides=[{'text': 'First line'}, {'text': 'Second line'}])


def test_stage_lyrics_follow_current_and_next_visible_slide():
    song = make_song()
    assert stage_lyrics(song, 0) == ('Example', 'First line', 'Second line')
    assert stage_lyrics(song, 1) == ('Example', 'Second line', '')
    assert stage_lyrics(song, -1) == ('Example', '', '')


def test_stage_lyrics_ignore_non_song_and_clear():
    assert stage_lyrics(None, 0) == ('', '', '')
    assert stage_lyrics(SimpleNamespace(name='media'), 0) == ('', '', '')


def test_all_hidden_song_does_not_display_operator_warning():
    song = make_song()
    song.display_slides = [{'text': 'All slides are hidden', 'verse': ''}]
    song.rendered_slides = [{'text': ''}]
    assert stage_lyrics(song, 0) == ('Example', '', '')


def make_screen(name, x):
    screen = MagicMock()
    screen.name.return_value = name
    screen.manufacturer.return_value = 'Example'
    screen.model.return_value = 'Monitor'
    screen.serialNumber.return_value = name
    screen.geometry.return_value = QtCore.QRect(x, 0, 1920, 1080)
    return screen


def test_stage_cannot_select_live_or_primary_screen():
    operator = make_screen('operator', 0)
    live = make_screen('live', 1920)
    stage = make_screen('stage', 3840)
    manager = SimpleNamespace(app=MagicMock(), window=MagicMock())
    manager.app.screens.return_value = [operator, live, stage]
    manager.app.primaryScreen.return_value = operator
    manager.window.screen.return_value = operator
    screens = [SimpleNamespace(geometry=live.geometry(), is_display=True)]
    with patch('openlp.core.ui.nativestage.ScreenList', return_value=screens):
        assert NativeStage.eligible_screens(manager) == [stage]


def test_missing_saved_stage_does_not_fall_back_to_other_display():
    stage = make_screen('stage', 3840)
    other = make_screen('other', 3840)
    manager = SimpleNamespace(target_key=screen_key(stage), eligible_screens=lambda: [other])
    assert NativeStage.selected_screen(manager) is None
