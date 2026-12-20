"""Local, independent confidence monitor for the worship team."""
from time import monotonic

from PySide6 import QtCore, QtGui, QtWidgets

from openlp.core.common.registry import Registry
from openlp.core.common.settings import Settings
from openlp.core.display.screens import ScreenList


SCREEN_KEY = 'core/native stage screen'
NOTES_KEY = 'core/native stage notes'
SERMON_LIMIT_SECONDS = 30 * 60


def screen_key(screen):
    """Require a matching screen identity and geometry; never fall back to another display."""
    rect = screen.geometry()
    return '|'.join(str(value) for value in (
        screen.name(), screen.manufacturer(), screen.model(), screen.serialNumber(),
        rect.x(), rect.y(), rect.width(), rect.height()))


def stage_lyrics(item, row):
    """Use the same visible, paginated lyrics as the live controller."""
    if item is None or item.name.lower() != 'songs' or not item.is_text():
        return '', '', ''
    slides = item.display_slides
    if not 0 <= row < len(slides):
        return item.title, '', ''
    current = slides[row].get('text', '')
    if not slides[row].get('verse') and not item.rendered_slides[row].get('text'):
        current = ''
    upcoming = slides[row + 1].get('text', '') if row + 1 < len(slides) else ''
    return item.title, current, upcoming


def presentation_key(item):
    """Identify live presentation items, not individual slides or other media."""
    if item is not None and item.name.lower() == 'presentations':
        return item.unique_identifier
    return None


class SermonTimer:
    """Measure elapsed presentation time independently of slide navigation and wall-clock changes."""

    def __init__(self, now=monotonic):
        self.now = now
        self.presentation = None
        self.started_at = None
        self.accumulated = 0.0

    @property
    def running(self):
        return self.started_at is not None

    def follow(self, presentation):
        if presentation == self.presentation:
            return
        self.presentation = presentation
        self.accumulated = 0.0
        self.started_at = self.now() if presentation is not None else None

    def elapsed(self):
        elapsed = self.accumulated
        if self.running:
            elapsed += max(0.0, self.now() - self.started_at)
        return int(elapsed)

    def pause(self):
        if self.running:
            self.accumulated += max(0.0, self.now() - self.started_at)
            self.started_at = None

    def resume(self):
        if self.presentation is not None and not self.running:
            self.started_at = self.now()

    def reset(self):
        self.accumulated = 0.0
        if self.running:
            self.started_at = self.now()


def sermon_display(elapsed):
    """Return the count-up display and warning color at or beyond the 30-minute mark."""
    minutes, seconds = divmod(max(0, elapsed), 60)
    return f'{minutes:02d}:{seconds:02d}', '#ff4545' if elapsed >= SERMON_LIMIT_SECONDS else '#ffffff'


class FitLabel(QtWidgets.QLabel):
    """Fit wrapped plain text inside the allocated region."""
    def __init__(self, parent, maximum, color, height_divisor=9, bold=False):
        super().__init__(parent)
        self.maximum = maximum
        self.height_divisor = height_divisor
        self.color = color
        font = self.font()
        font.setBold(bold)
        self.setFont(font)
        self.setTextFormat(QtCore.Qt.TextFormat.PlainText)
        self.setWordWrap(True)
        self.setAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
        self.setStyleSheet('color: ' + color + '; background: transparent;')
        self.setSizePolicy(QtWidgets.QSizePolicy.Policy.Ignored, QtWidgets.QSizePolicy.Policy.Ignored)

    def set_color(self, color):
        if color != self.color:
            self.color = color
            self.setStyleSheet('color: ' + color + '; background: transparent;')

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.fit_text()

    def set_content(self, text):
        if self.text() != text:
            self.setText(text)
            self.fit_text()

    def fit_text(self):
        if not self.text() or self.width() <= 1 or self.height() <= 1:
            return
        font = self.font()
        flags = QtCore.Qt.TextFlag.TextWordWrap.value | QtCore.Qt.AlignmentFlag.AlignCenter.value
        maximum = max(12, min(self.maximum, self.window().height() // self.height_divisor))
        for size in range(maximum, 9, -2):
            font.setPixelSize(size)
            rect = QtGui.QFontMetrics(font).boundingRect(
                QtCore.QRect(0, 0, max(1, self.width() - 8), 100000), flags, self.text())
            if rect.height() <= self.height() - 4 and rect.width() <= self.width() - 8:
                break
        self.setFont(font)


class StageWindow(QtWidgets.QWidget):
    """An independent borderless window; never parent it to the operator window."""

    def __init__(self):
        super().__init__(None, QtCore.Qt.WindowType.Tool | QtCore.Qt.WindowType.FramelessWindowHint |
                         QtCore.Qt.WindowType.WindowDoesNotAcceptFocus)
        self.setAttribute(QtCore.Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setWindowTitle('Stage Monitor')
        self.setStyleSheet('background-color: #000000; color: #ffffff;')
        outer = QtWidgets.QVBoxLayout(self)
        outer.setContentsMargins(32, 20, 32, 20)
        self.pages = QtWidgets.QStackedWidget(self)
        outer.addWidget(self.pages)

        self.worship = QtWidgets.QWidget(self.pages)
        layout = QtWidgets.QVBoxLayout(self.worship)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)
        top = QtWidgets.QHBoxLayout()
        self.title = QtWidgets.QLabel('Stage Monitor')
        self.title.setTextFormat(QtCore.Qt.TextFormat.PlainText)
        self.title.setStyleSheet('font-size: 24px; color: #a8a8a8;')
        self.clock = QtWidgets.QLabel()
        self.clock.setStyleSheet('font-size: 30px; font-weight: bold;')
        top.addWidget(self.title, 1)
        top.addWidget(self.clock)
        layout.addLayout(top)
        self.current = FitLabel(self.worship, 112, '#ffffff')
        layout.addWidget(self.current, 6)
        self.next_caption = QtWidgets.QLabel('NEXT')
        self.next_caption.setStyleSheet('font-size: 18px; color: #f7d774;')
        layout.addWidget(self.next_caption)
        self.upcoming = FitLabel(self.worship, 88, '#f7d774', height_divisor=7)
        layout.addWidget(self.upcoming, 3)
        self.notes = FitLabel(self.worship, 36, '#a7c7fa')
        self.notes.hide()
        layout.addWidget(self.notes, 2)
        self.pages.addWidget(self.worship)

        self.sermon = QtWidgets.QWidget(self.pages)
        sermon_layout = QtWidgets.QVBoxLayout(self.sermon)
        sermon_layout.setContentsMargins(0, 0, 0, 0)
        sermon_layout.setSpacing(12)
        self.sermon_clock_caption = FitLabel(self.sermon, 36, '#aaaaaa')
        self.sermon_clock_caption.set_content('CURRENT TIME')
        self.sermon_clock = FitLabel(self.sermon, 150, '#ffffff', height_divisor=6, bold=True)
        self.timer_caption = FitLabel(self.sermon, 36, '#aaaaaa')
        self.timer_caption.set_content('SERMON TIMER')
        self.sermon_elapsed = FitLabel(self.sermon, 260, '#ffffff', height_divisor=4, bold=True)
        sermon_layout.addWidget(self.sermon_clock_caption, 1)
        sermon_layout.addWidget(self.sermon_clock, 3)
        sermon_layout.addSpacing(16)
        sermon_layout.addWidget(self.timer_caption, 1)
        sermon_layout.addWidget(self.sermon_elapsed, 5)
        self.pages.addWidget(self.sermon)

    def present(self, title, current, upcoming, notes):
        self.pages.setCurrentWidget(self.worship)
        self.title.setText(title or 'Stage Monitor')
        self.clock.setText(QtCore.QTime.currentTime().toString('h:mm AP'))
        self.current.set_content(current or (' ' if title else 'Waiting for worship'))
        self.next_caption.setVisible(bool(upcoming))
        self.upcoming.setVisible(bool(upcoming))
        self.upcoming.set_content(upcoming)
        self.notes.setVisible(bool(notes))
        self.notes.set_content(notes)

    def present_sermon(self, elapsed, running):
        self.pages.setCurrentWidget(self.sermon)
        self.sermon_clock.set_content(QtCore.QTime.currentTime().toString('h:mm AP'))
        self.timer_caption.set_content('SERMON TIMER' if running else 'SERMON TIMER · PAUSED')
        value, color = sermon_display(elapsed)
        self.sermon_elapsed.set_content(value)
        self.sermon_elapsed.set_color(color)


class NativeStage(QtCore.QObject):
    """Manage one explicitly selected, independent external display."""
    def __init__(self, window):
        super().__init__(window)
        self.window = window
        Settings.extend_default_settings({SCREEN_KEY: '', NOTES_KEY: False})
        self.settings = Registry().get('settings')
        # Create a stage window only after a valid independent display is found.
        self.stage = None
        self.sermon_timer = SermonTimer()
        self.target_key = self.settings.value(SCREEN_KEY)
        self.menu = window.view_menu.addMenu('Stage Monitor')
        self.menu.aboutToShow.connect(self.rebuild_menu)
        self.app = QtWidgets.QApplication.instance()
        self.app.screenRemoved.connect(self.screen_removed)
        self.timer = QtCore.QTimer(self)
        self.timer.timeout.connect(self.refresh)
        self.timer.start(250)
        self.refresh()

    def eligible_screens(self):
        live_geometries = [screen.geometry for screen in ScreenList() if screen.is_display]
        return [screen for screen in self.app.screens()
                if screen != self.app.primaryScreen() and screen != self.window.screen()
                and screen.geometry() not in live_geometries]

    def selected_screen(self):
        if not self.target_key:
            return None
        matches = [screen for screen in self.eligible_screens() if screen_key(screen) == self.target_key]
        return matches[0] if len(matches) == 1 else None

    def rebuild_menu(self):
        self.menu.clear()
        off = self.menu.addAction('Off')
        off.setCheckable(True)
        off.setChecked(not self.target_key)
        off.triggered.connect(lambda checked=False: self.select(''))
        screens = self.eligible_screens()
        for screen in screens:
            rect = screen.geometry()
            name = screen.name() or 'External display'
            label = f'{name} ({rect.width()} x {rect.height()}, {rect.x()}, {rect.y()})'
            key = screen_key(screen)
            action = self.menu.addAction(label)
            action.setCheckable(True)
            action.setChecked(key == self.target_key)
            action.triggered.connect(lambda checked=False, key=key: self.select(key))
        if not screens:
            hint = self.menu.addAction('Connect a separate extended display')
            hint.setEnabled(False)
        elif self.target_key and self.selected_screen() is None:
            hint = self.menu.addAction('Saved stage display unavailable')
            hint.setEnabled(False)
        self.menu.addSeparator()
        notes = self.menu.addAction('Show song notes on stage')
        notes.setCheckable(True)
        notes.setChecked(self.settings.value(NOTES_KEY))
        notes.toggled.connect(lambda enabled: self.settings.setValue(NOTES_KEY, enabled))
        self.menu.addSeparator()
        active = self.sermon_timer.presentation is not None
        toggle = self.menu.addAction('Pause sermon timer' if self.sermon_timer.running else 'Resume sermon timer')
        toggle.setEnabled(active)
        toggle.triggered.connect(self.toggle_sermon_timer)
        reset = self.menu.addAction('Reset sermon timer')
        reset.setEnabled(active)
        reset.triggered.connect(self.reset_sermon_timer)

    def toggle_sermon_timer(self):
        if self.sermon_timer.running:
            self.sermon_timer.pause()
        else:
            self.sermon_timer.resume()
        self.refresh()

    def reset_sermon_timer(self):
        self.sermon_timer.reset()
        self.refresh()

    def discard_stage(self):
        """Close the independent window before switching screens or handling disconnects."""
        if self.stage is not None:
            stage, self.stage = self.stage, None
            stage.hide()
            stage.close()
            stage.deleteLater()

    def select(self, key):
        self.discard_stage()
        self.target_key = key
        self.settings.setValue(SCREEN_KEY, key)
        self.refresh()

    def screen_removed(self, screen):
        # Qt can relocate native windows to the operator screen on disconnect.
        self.discard_stage()

    def refresh(self):
        controller = self.window.live_controller
        item = controller.service_item
        presentation = presentation_key(item)
        self.sermon_timer.follow(presentation)
        screen = self.selected_screen()
        if screen is None:
            self.discard_stage()
            return
        if self.stage is None:
            self.stage = StageWindow()
            # Set the target geometry before creating the native handle to avoid
            # ever showing a default-size tool window on the operator display.
            self.stage.setGeometry(screen.geometry())
            self.stage.winId()
            self.stage.windowHandle().setScreen(screen)
            self.stage.setGeometry(screen.geometry())
        if presentation is not None:
            self.stage.present_sermon(self.sermon_timer.elapsed(), self.sermon_timer.running)
        else:
            title, current, upcoming = stage_lyrics(item, controller.selected_row)
            notes = ''
            if self.settings.value(NOTES_KEY) and title:
                notes_item = getattr(self.window, '_song_notes_item', None)
                if notes_item is not None and notes_item.unique_identifier == item.unique_identifier:
                    notes = self.window.song_notes_text.toPlainText()
            self.stage.present(title, current, upcoming, notes)
        if self.stage.geometry() != screen.geometry() or self.stage.windowHandle().screen() != screen:
            self.stage.hide()
            self.stage.windowHandle().setScreen(screen)
            self.stage.setGeometry(screen.geometry())
        if not self.stage.isVisible():
            self.stage.show()

    def close(self):
        self.timer.stop()
        self.discard_stage()
