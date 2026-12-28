#!/usr/bin/env python3
"""SPT Stash — small reusable UI widgets."""

import math
import threading
from pathlib import Path
from urllib.parse import urlsplit

from PySide6.QtCore import Property, QEasingCurve, QPointF, QPropertyAnimation, QRectF, QSize, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QBrush, QColor, QFont, QImage, QPainter, QPainterPath, QPen, QPixmap, QTextDocument
from PySide6.QtWidgets import (
    QAbstractButton,
    QComboBox,
    QGraphicsOpacityEffect,
    QLabel,
    QLineEdit,
    QPushButton,
    QSizePolicy,
    QStyle,
    QStyledItemDelegate,
    QTextBrowser,
    QWidget,
)

from ..catalog.dependencies import check_dep_status
from ..catalog.http import urlopen_with_certs
from ..paths import IMAGE_CACHE_DIR
from .theme import (
    ACCENT,
    ACCENT_HOVER,
    BG,
    BORDER,
    BORDER_HOVER,
    SUCCESS,
    SURFACE,
    SURFACE_2,
    SURFACE_3,
    TEXT,
    TEXT_MUTED,
    TOAST_BG,
    TOAST_BORDER,
    TOAST_TEXT,
    TRACK_BG,
    TRACK_BORDER,
    WARNING,
)


class ClickableLabel(QLabel):
    """QLabel that only emits clicked when the click lands on actual text."""

    clicked = Signal()

    def __init__(self, text="", parent=None):
        super().__init__(text, parent)
        self.setCursor(Qt.PointingHandCursor)
        self._text_rect = QRectF()

    def mouseReleaseEvent(self, event):
        if self._text_rect.contains(event.position()):
            self.clicked.emit()
        else:
            super().mouseReleaseEvent(event)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._update_text_rect()

    def setText(self, text):
        super().setText(text)
        self._update_text_rect()

    def _update_text_rect(self):
        doc = QTextDocument(self)
        doc.setHtml(self.text())
        doc.setTextWidth(self.contentsRect().width())
        self._text_rect = QRectF(QPointF(), doc.size())


class WrapLabel(QLabel):
    """A label that wraps to the width it is given and grows taller, so long text never widens its panel."""

    def __init__(self, text="", parent=None):
        super().__init__(text, parent)
        self.setWordWrap(True)
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)

    def _fit(self):
        self.setMinimumHeight(0)  # heightForWidth never answers less than the current minimum
        self.setMinimumHeight(self.heightForWidth(self.width()))

    def setText(self, text):
        super().setText(text)
        self._fit()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._fit()


class LinkButton(QPushButton):
    """Flat button styled like an inline hyperlink; clickable area matches text."""

    def __init__(self, text, color=ACCENT, underline=True, parent=None):
        super().__init__(text, parent)
        self.setFlat(True)
        self.setCursor(Qt.PointingHandCursor)
        deco = "underline" if underline else "none"
        self.setStyleSheet(f"""
            QPushButton {{
                border: none;
                background: transparent;
                color: {color};
                padding: 0px;
                margin: 0px;
                font-size: 11.5px;
                text-decoration: {deco};
            }}
            QPushButton:hover {{ color: {ACCENT_HOVER}; }}
        """)
        self.setSizePolicy(QSizePolicy.Maximum, QSizePolicy.Preferred)


class ToggleSwitch(QAbstractButton):
    """Modern iOS/HTML-style animated toggle switch."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setCheckable(True)
        self.setChecked(False)
        self.setFixedSize(36, 20)
        self.setCursor(Qt.PointingHandCursor)
        self._offset = 3.0

        self._anim = QPropertyAnimation(self, b"offset", self)
        self._anim.setDuration(120)
        self._anim.setEasingCurve(QEasingCurve.InOutQuad)
        self.toggled.connect(self._on_toggled)

    def _get_offset(self):
        return self._offset

    def _set_offset(self, val):
        self._offset = val
        self.update()

    offset = Property(float, _get_offset, _set_offset)

    def _on_toggled(self, checked):
        target = 18.5 if checked else 3.0
        self._anim.stop()
        self._anim.setStartValue(self._offset)
        self._anim.setEndValue(target)
        self._anim.start()

    def setChecked(self, checked):
        super().setChecked(checked)
        self._offset = 18.5 if checked else 3.0
        self.update()

    def sizeHint(self):
        return QSize(36, 20)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)

        w = 34.0
        h = 19.0
        x = 1.0
        y = 0.5
        radius = h / 2.0

        if self.isChecked():
            track_bg = QColor(74, 222, 128, 40)
            track_border = QColor(74, 222, 128, 100)
            knob_color = QColor(SUCCESS)
        else:
            track_bg = QColor(TRACK_BG)
            track_border = QColor(TRACK_BORDER)
            knob_color = QColor(TEXT_MUTED)

        painter.setBrush(QBrush(track_bg))
        painter.setPen(QPen(track_border, 1.0))
        painter.drawRoundedRect(QRectF(x, y, w, h), radius, radius)

        knob_d = 13.0
        knob_y = y + (h - knob_d) / 2.0
        painter.setBrush(QBrush(knob_color))
        painter.setPen(Qt.NoPen)
        painter.drawEllipse(QRectF(self._offset, knob_y, knob_d, knob_d))
        painter.end()


class ThemedComboBox(QComboBox):
    """A dropdown whose list takes the stylesheet's item rules (hover highlight): Qt's default popup delegate ignores them."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setItemDelegate(QStyledItemDelegate(self))
        # The popup's frame paints from the system palette unless it has a rule of its own (a light theme shows white bars
        # around the list). The app-wide stylesheet can't reach it, so it has to be set on the frame itself.
        self.view().parentWidget().setStyleSheet(
            f"QComboBoxPrivateContainer {{ background-color: {SURFACE}; border: 1px solid {BORDER}; }}"
        )

    def showPopup(self):
        super().showPopup()
        self.view().doItemsLayout()  # the first time, the rows were laid out before the stylesheet gave them their height


class SearchField(QWidget):
    """QLineEdit with a left-aligned search icon, matching V4 toolbar style."""

    textChanged = Signal(str)

    def __init__(self, parent=None, width=320, placeholder="Search mods..."):
        super().__init__(parent)
        self._width = width
        self.setMaximumWidth(width)  # it gives way before the buttons next to it do, instead of sitting under them
        self.setMinimumWidth(min(width, 100))
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.setFixedHeight(32)

        self.line_edit = QLineEdit(self)
        self.line_edit.setPlaceholderText(placeholder)
        self.line_edit.textChanged.connect(self.textChanged.emit)
        self.line_edit.setGeometry(0, 0, width, 32)
        # Pad left so typed text doesn't overlap the icon
        self.line_edit.setStyleSheet("padding-left: 30px;")

        icon_lbl = QLabel(self)
        icon_lbl.setPixmap(_search_pixmap())
        icon_lbl.setStyleSheet("background: transparent;")
        icon_lbl.setFixedSize(14, 14)
        icon_lbl.move(10, (32 - 14) // 2)

    def sizeHint(self):
        return QSize(self._width, 32)

    def resizeEvent(self, event):
        self.line_edit.setGeometry(0, 0, self.width(), 32)
        super().resizeEvent(event)

    def text(self):
        return self.line_edit.text()

    def setText(self, text):  # the SVM prompt pre-fills the Browse search through this
        self.line_edit.setText(text)




def _nav_pixmap(name, size=16, color=TEXT_MUTED):  # 1space added to avoid conflict marker
    """Render small monochrome nav/action icons as QPixmap."""
    pix = QPixmap(size, size)
    pix.fill(Qt.transparent)
    painter = QPainter(pix)
    painter.setRenderHint(QPainter.Antialiasing)
    pen = QPen(QColor(color), 1.5)
    painter.setPen(pen)
    painter.setBrush(Qt.NoBrush)

    if name == "installed":
        # stacked box / archive shape
        painter.drawRect(2, 5, 12, 8)
        painter.drawLine(5, 5, 5, 2)
        painter.drawLine(11, 5, 11, 2)
        painter.drawLine(5, 2, 11, 2)
    elif name == "presets":
        # tag shape
        path = QPainterPath()
        path.moveTo(4, 2)
        path.lineTo(11, 2)
        path.lineTo(14, 8)
        path.lineTo(8, 14)
        path.lineTo(4, 10)
        path.closeSubpath()
        painter.drawPath(path)
        painter.drawEllipse(7, 5, 2, 2)
    elif name == "browse":
        # magnifying glass
        painter.drawEllipse(QRectF(1.5, 1.5, 9, 9))
        painter.drawLine(int(size - 4), int(size - 4), size - 1, size - 1)
    elif name == "install":
        # downward arrow into tray
        painter.drawLine(8, 2, 8, 11)
        painter.drawLine(5, 8, 8, 11)
        painter.drawLine(11, 8, 8, 11)
        painter.drawRect(2, 12, 12, 2)
    elif name == "performance":
        # lightning bolt
        path = QPainterPath()
        path.moveTo(9, 1)
        path.lineTo(5, 8)
        path.lineTo(9, 8)
        path.lineTo(7, 15)
        path.lineTo(13, 6)
        path.lineTo(9, 6)
        path.closeSubpath()
        painter.drawPath(path)
    elif name == "settings":
        # gear-ish circle with teeth dots
        painter.drawEllipse(QRectF(4, 4, 8, 8))
        cx, cy = size / 2, size / 2
        for angle in range(0, 360, 45):
            x = cx + 6.5 * math.cos(math.radians(angle))
            y = cy + 6.5 * math.sin(math.radians(angle))
            painter.drawEllipse(QRectF(x - 1, y - 1, 2, 2))
    elif name == "refresh":
        # circular arrow
        painter.drawArc(QRectF(2, 2, 12, 12), 45 * 16, 270 * 16)
        painter.drawLine(12, 3, 14, 6)
        painter.drawLine(14, 6, 11, 7)
    elif name == "folder":
        painter.drawRect(2, 5, 12, 9)
        painter.drawLine(2, 7, 14, 7)
        painter.drawLine(5, 5, 7, 3)
        painter.drawLine(7, 3, 10, 3)
    elif name == "external":
        painter.drawRect(2, 2, 10, 10)
        painter.drawLine(7, 7, 14, 0)
        painter.drawLine(10, 0, 14, 0)
        painter.drawLine(14, 4, 14, 0)
    elif name == "trash":
        painter.drawRect(4, 5, 8, 10)
        painter.drawLine(3, 5, 13, 5)
        painter.drawLine(6, 3, 10, 3)
        painter.drawLine(6, 7, 6, 13)
        painter.drawLine(10, 7, 10, 13)

    painter.end()
    return pix


def _search_pixmap():
    """Render a small magnifying-glass icon as QPixmap."""
    return _nav_pixmap("browse", size=14, color=TEXT_MUTED)


class CheckBox(QWidget):
    """Custom painted checkbox matching V4 tokens (rounded square + accent fill)."""

    toggled = Signal(bool)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._checked = False
        self.setFixedSize(18, 18)
        self.setCursor(Qt.PointingHandCursor)
        self.setToolTip("Select row")

    def isChecked(self):
        return self._checked

    def setChecked(self, checked):
        if self._checked != bool(checked):
            self._checked = bool(checked)
            self.update()
            self.toggled.emit(self._checked)

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.setChecked(not self._checked)
        super().mousePressEvent(event)

    def paintEvent(self, event):
        from PySide6.QtGui import QPainter

        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        rect = self.rect().adjusted(1, 1, -1, -1)

        if self._checked:
            painter.setBrush(QBrush(QColor(ACCENT)))
            painter.setPen(QPen(QColor(ACCENT), 1))
        else:
            painter.setBrush(QBrush(QColor(SURFACE)))
            painter.setPen(QPen(QColor(TRACK_BORDER), 1))

        painter.drawRoundedRect(rect, 4, 4)

        if self._checked:
            painter.setPen(QPen(QColor(BG), 2))
            painter.setBrush(Qt.NoBrush)
            x = rect.x() + 4
            y = rect.y() + 7
            w = rect.width() - 8
            h = rect.height() - 8
            path = QPainterPath()
            path.moveTo(x, y + h * 0.35)
            path.lineTo(x + w * 0.4, y + h)
            path.lineTo(x + w, y)
            painter.drawPath(path)


class RemoteImageTextBrowser(QTextBrowser):
    """QTextBrowser that downloads remote <img> resources in the background and caches them to disk + memory."""

    _image_ready = Signal(str, QImage)
    # Image URLs that failed, and hosts that answered 403, are not asked again until the app restarts. Qt asks for a
    # missing image on every repaint, so without this each hover or click repeats the request.
    _failed = set()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setOpenExternalLinks(True)
        self.document().setDefaultStyleSheet(f"a {{ color: {ACCENT}; }}")  # Qt's own link blue is unreadable on dark
        self._memory_cache = {}
        self._loading = set()
        self._image_ready.connect(self._show_image)

    def loadResource(self, type_id, name):
        if type_id == QTextDocument.ResourceType.ImageResource:
            url_str = name.toString() if hasattr(name, "toString") else str(name)
            if url_str in self._memory_cache:
                return self._memory_cache[url_str]

            if url_str.startswith(("http://", "https://")):
                local_path = IMAGE_CACHE_DIR / Path(url_str).name

                if local_path.exists():
                    img = QImage(str(local_path))
                    if not img.isNull():
                        self._memory_cache[url_str] = img
                        return img

                if url_str not in self._loading and not self._failed & {url_str, urlsplit(url_str).netloc}:
                    self._loading.add(url_str)
                    threading.Thread(target=self._download, args=(url_str, local_path), daemon=True).start()
                blank = QImage(1, 1, QImage.Format_ARGB32)  # nothing to see, instead of the broken-image icon
                blank.fill(Qt.transparent)
                return blank
        return super().loadResource(type_id, name)

    def _download(self, url_str, local_path):
        """Runs on a daemon thread, so closing the window never waits for it."""
        img = QImage()
        try:
            if img.loadFromData(urlopen_with_certs(url_str, timeout=5).read()):
                img.save(str(local_path))
        except Exception as e:
            if getattr(e, "code", None) == 403:
                self._failed.add(urlsplit(url_str).netloc)
        if img.isNull():
            self._failed.add(url_str)
        try:
            self._image_ready.emit(url_str, img)
        except RuntimeError:
            pass  # the window was closed meanwhile

    def _show_image(self, url_str, img):
        self._loading.discard(url_str)
        if img.isNull():
            return
        self._memory_cache[url_str] = img
        doc = self.document()
        doc.addResource(QTextDocument.ResourceType.ImageResource, QUrl(url_str), img)
        doc.markContentsDirty(0, doc.characterCount())  # lay the page out again, now at the image's size


class ModItemDelegate(QStyledItemDelegate):
    """Custom list-item painter for the mod catalog (V4 tokens)."""

    def sizeHint(self, option, index):
        return QSize(option.rect.width(), 64)

    def paint(self, painter, option, index):
        painter.save()
        painter.setRenderHint(QPainter.Antialiasing)

        rect = option.rect.adjusted(4, 3, -4, -3)
        mod = index.data(Qt.UserRole)
        is_selected = bool(option.state & QStyle.State_Selected)
        is_hovered = bool(option.state & QStyle.State_MouseOver)

        if not mod:
            painter.restore()
            return

        status, _ = check_dep_status(mod.get("title", ""), mod.get("link"))

        if status == "ENABLED":
            border_color = QColor(SUCCESS)
        elif status == "STAGED_DISABLED":
            border_color = QColor(WARNING)
        elif is_selected:
            border_color = QColor(ACCENT)
        elif is_hovered:
            border_color = QColor(BORDER_HOVER)
        else:
            border_color = QColor(BORDER)

        if is_selected:
            bg_color = QColor(SURFACE_2)
        elif is_hovered:
            bg_color = QColor(SURFACE_3)
        else:
            bg_color = QColor(SURFACE)

        painter.setBrush(QBrush(bg_color))
        painter.setPen(QPen(border_color, 1.0))
        painter.drawRoundedRect(rect, 8, 8)

        font_title = QFont("Ubuntu", 11, QFont.Bold)
        painter.setFont(font_title)
        painter.setPen(QPen(QColor(TEXT)))

        title = mod.get("title", "Unknown")
        title_rect = rect.adjusted(12, 8, -150, -28)
        metrics = painter.fontMetrics()
        elided_title = metrics.elidedText(title, Qt.ElideRight, max(50, title_rect.width()))
        painter.drawText(title_rect, Qt.AlignLeft | Qt.AlignVCenter, elided_title)

        font_sub = QFont("Ubuntu", 9)
        painter.setFont(font_sub)
        painter.setPen(QPen(QColor(TEXT_MUTED)))

        author = mod.get("creator", "Community")
        ver = mod.get("version", "")
        spt_ver = mod.get("spt_version", "")

        sub_text = f"by {author}"
        if ver:
            sub_text += f"  •  v{ver}"
        if spt_ver:
            sub_text += f"  •  {spt_ver}"

        sub_rect = rect.adjusted(12, 30, -150, -6)
        elided_sub = painter.fontMetrics().elidedText(sub_text, Qt.ElideRight, max(50, sub_rect.width()))
        painter.drawText(sub_rect, Qt.AlignLeft | Qt.AlignVCenter, elided_sub)

        dl_cnt = mod.get("downloads", 0)
        end_cnt = mod.get("endorsements", 0)
        stats_str = ""
        if dl_cnt:
            stats_str += f" {dl_cnt:,} "
        if end_cnt:
            stats_str += f" {end_cnt}"

        if stats_str:
            painter.setFont(QFont("Ubuntu", 9, QFont.Bold))
            painter.setPen(QPen(QColor(TEXT_MUTED)))
            painter.drawText(rect.adjusted(-12, 0, -12, 0), Qt.AlignRight | Qt.AlignVCenter, stats_str.strip())

        painter.restore()


class ToastNotification(QLabel):
    """Floating pill notification with smooth fade-in and fade-out animations."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAlignment(Qt.AlignCenter)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.opacity_effect = QGraphicsOpacityEffect(self)
        self.setGraphicsEffect(self.opacity_effect)
        self.opacity_effect.setOpacity(0.0)
        self.hide()

        self._fade_anim = QPropertyAnimation(self.opacity_effect, b"opacity")
        self._fade_anim.setDuration(220)
        self._fade_anim.setEasingCurve(QEasingCurve.InOutQuad)

        self._hide_timer = QTimer(self)
        self._hide_timer.setSingleShot(True)
        self._hide_timer.timeout.connect(self._fade_out)

    def show_message(
        self,
        text,
        duration_ms=2200,
        bg_color=TOAST_BG,
        border_color=TOAST_BORDER,
        text_color=TOAST_TEXT,
    ):
        self.setText(text)
        self.setStyleSheet(f"""
            QLabel {{
                background-color: {bg_color};
                color: {text_color};
                border: 2px solid {border_color};
                border-radius: 10px;
                padding: 10px 24px;
                font-size: 13px;
                font-weight: bold;
            }}
        """)
        self.adjustSize()

        if self.parent():
            p_rect = self.parent().rect()
            x = (p_rect.width() - self.width()) // 2
            y = p_rect.height() - self.height() - 36
            self.move(max(10, x), max(10, y))

        self.show()
        self.raise_()

        self._fade_anim.stop()
        self._fade_anim.setStartValue(self.opacity_effect.opacity())
        self._fade_anim.setEndValue(1.0)
        self._fade_anim.start()

        self._hide_timer.start(duration_ms)

    def _fade_out(self):
        self._fade_anim.stop()
        self._fade_anim.setStartValue(self.opacity_effect.opacity())
        self._fade_anim.setEndValue(0.0)
        self._fade_anim.finished.connect(self._on_fade_out_finished)
        self._fade_anim.start()

    def _on_fade_out_finished(self):
        try:
            self._fade_anim.finished.disconnect(self._on_fade_out_finished)
        except Exception:
            pass
        if self.opacity_effect.opacity() <= 0.01:
            self.hide()
