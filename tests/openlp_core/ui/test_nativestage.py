"""Tests for the native stage monitor's content and screen selection."""
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from PySide6 import QtCore, QtWidgets

from openlp.core.ui.nativestage import (NativeStage, SermonTimer, StageWindow, presentation_key, screen_key,
                                      sermon_display, stage_lyrics)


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


def test_presentation_key_ignores_other_items():
    assert presentation_key(None) is None
    assert presentation_key(make_song()) is None
    assert presentation_key(SimpleNamespace(name='media')) is None
    assert presentation_key(SimpleNamespace(name='presentations', unique_identifier='sermon')) == 'sermon'


def test_sermon_timer_starts_only_for_a_presentation_and_survives_slide_changes():
    now = MagicMock(return_value=100.0)
    timer = SermonTimer(now=now)
    assert timer.elapsed() == 0
    assert not timer.running
    timer.follow('sermon')
    assert timer.running
    now.return_value = 225.0
    timer.follow('sermon')  # Same live item; slide navigation must not restart the timer.
    assert timer.elapsed() == 125
    timer.follow('new sermon')
    assert timer.elapsed() == 0
    assert timer.running
    timer.follow(None)
    assert timer.elapsed() == 0
    assert not timer.running


def test_sermon_timer_pause_resume_and_reset():
    now = MagicMock(return_value=100.0)
    timer = SermonTimer(now=now)
    timer.follow('sermon')
    now.return_value = 160.5
    timer.pause()
    now.return_value = 200.0
    assert timer.elapsed() == 60
    timer.resume()
    now.return_value = 210.5
    assert timer.elapsed() == 71
    timer.reset()
    assert timer.elapsed() == 0
    assert timer.running
    timer.pause()
    timer.reset()
    assert timer.elapsed() == 0
    assert not timer.running


def test_sermon_timer_is_white_until_exactly_30_minutes_and_never_stops():
    assert sermon_display(0) == ('00:00', '#ffffff')
    assert sermon_display(1799) == ('29:59', '#ffffff')
    assert sermon_display(1800) == ('30:00', '#ff4545')
    assert sermon_display(3661) == ('61:01', '#ff4545')


def test_stage_window_switches_between_worship_and_sermon(qapp):
    stage = StageWindow()
    try:
        stage.resize(1920, 1080)
        stage.show()
        stage.present('Example', 'Current lyric', 'Upcoming lyric', '')
        QtWidgets.QApplication.processEvents()
        assert stage.pages.currentWidget() is stage.worship
        assert stage.current.maximum == 112
        assert stage.upcoming.maximum == 88
        assert stage.current.text() == 'Current lyric'
        assert stage.upcoming.text() == 'Upcoming lyric'
        assert stage.upcoming.font().pixelSize() == 88

        stage.present_sermon(1799, True)
        QtWidgets.QApplication.processEvents()
        assert stage.pages.currentWidget() is stage.sermon
        assert stage.sermon_clock.text()
        assert stage.sermon_elapsed.text() == '29:59'
        assert stage.sermon_elapsed.color == '#ffffff'

        stage.present_sermon(1800, False)
        assert stage.sermon_elapsed.text() == '30:00'
        assert stage.sermon_elapsed.color == '#ff4545'
        assert 'PAUSED' in stage.timer_caption.text()

        stage.present('Example', 'Next lyric', '', '')
        QtWidgets.QApplication.processEvents()
        assert stage.pages.currentWidget() is stage.worship
        assert stage.current.text() == 'Next lyric'
        assert not stage.upcoming.isVisible()
    finally:
        stage.close()
        stage.deleteLater()


def test_discard_stage_closes_native_window_and_removes_reference():
    stage = MagicMock()
    manager = SimpleNamespace(stage=stage)
    NativeStage.discard_stage(manager)
    assert manager.stage is None
    stage.hide.assert_called_once()
    stage.close.assert_called_once()
    stage.deleteLater.assert_called_once()
