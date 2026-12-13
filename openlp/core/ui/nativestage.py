"""Local, independent confidence monitor for the worship team."""
from PySide6 import QtCore, QtGui, QtWidgets

from openlp.core.common.registry import Registry
from openlp.core.common.settings import Settings
from openlp.core.display.screens import ScreenList


SCREEN_KEY = 'core/native stage screen'
NOTES_KEY = 'core/native stage notes'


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


class FitLabel(QtWidgets.QLabel):
    """Fit wrapped plain text inside the allocated region."""
    def __init__(self, parent, maximum, color):
        super().__init__(parent)
        self.maximum = maximum
        self.setTextFormat(QtCore.Qt.TextFormat.PlainText)
        self.setWordWrap(True)
        self.setAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
        self.setStyleSheet('color: ' + color + '; background: transparent;')
        self.setSizePolicy(QtWidgets.QSizePolicy.Policy.Ignored, QtWidgets.QSizePolicy.Policy.Ignored)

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
        maximum = max(12, min(self.maximum, self.window().height() // 9))
        for size in range(maximum, 9, -2):
            font.setPixelSize(size)
            rect = QtGui.QFontMetrics(font).boundingRect(
                QtCore.QRect(0, 0, max(1, self.width() - 8), 100000), flags, self.text())
            if rect.height() <= self.height() - 4:
                break
        self.setFont(font)


class StageWindow(QtWidgets.QWidget):
    """A native borderless window, not a web page or an OpenLP live display."""
    def __init__(self, parent):
        super().__init__(parent, QtCore.Qt.WindowType.Tool | QtCore.Qt.WindowType.FramelessWindowHint |
                         QtCore.Qt.WindowType.WindowDoesNotAcceptFocus)
        self.setAttribute(QtCore.Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setWindowTitle('Stage Monitor')
        self.setStyleSheet('background-color: #000000; color: #ffffff;')
        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(32, 20, 32, 20)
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
        self.current = FitLabel(self, 112, '#ffffff')
        layout.addWidget(self.current, 6)
        self.next_caption = QtWidgets.QLabel('NEXT')
        self.next_caption.setStyleSheet('font-size: 18px; color: #f7d774;')
        layout.addWidget(self.next_caption)
        self.upcoming = FitLabel(self, 70, '#f7d774')
        layout.addWidget(self.upcoming, 3)
        self.notes = FitLabel(self, 36, '#a7c7fa')
        self.notes.hide()
        layout.addWidget(self.notes, 2)

    def present(self, title, current, upcoming, notes):
        self.title.setText(title or 'Stage Monitor')
        self.clock.setText(QtCore.QTime.currentTime().toString('h:mm AP'))
        self.current.set_content(current or (' ' if title else 'Waiting for worship'))
        self.next_caption.setVisible(bool(upcoming))
        self.upcoming.setVisible(bool(upcoming))
        self.upcoming.set_content(upcoming)
        self.notes.setVisible(bool(notes))
        self.notes.set_content(notes)


class NativeStage(QtCore.QObject):
    """Manage one explicitly selected, independent external display."""
    def __init__(self, window):
        super().__init__(window)
        self.window = window
        Settings.extend_default_settings({SCREEN_KEY: '', NOTES_KEY: False})
        self.settings = Registry().get('settings')
        self.stage = StageWindow(window)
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

    def select(self, key):
        self.stage.hide()
        self.target_key = key
        self.settings.setValue(SCREEN_KEY, key)
        self.refresh()

    def screen_removed(self, screen):
        # Qt can move windows to the primary screen when a monitor is unplugged.
        # Hide immediately and only reopen if the exact target remains eligible.
        self.stage.hide()

    def refresh(self):
        screen = self.selected_screen()
        if screen is None:
            if self.stage.isVisible():
                self.stage.hide()
            return
        controller = self.window.live_controller
        item = controller.service_item
        title, current, upcoming = stage_lyrics(item, controller.selected_row)
        notes = ''
        if self.settings.value(NOTES_KEY) and title:
            notes_item = getattr(self.window, '_song_notes_item', None)
            if notes_item is not None and notes_item.unique_identifier == item.unique_identifier:
                notes = self.window.song_notes_text.toPlainText()
        self.stage.present(title, current, upcoming, notes)
        if not self.stage.isVisible() or self.stage.geometry() != screen.geometry():
            # Borderless full-screen avoids macOS separate fullscreen Spaces.
            self.stage.winId()
            self.stage.windowHandle().setScreen(screen)
            self.stage.setGeometry(screen.geometry())
            self.stage.show()

    def close(self):
        self.timer.stop()
        self.stage.close()
