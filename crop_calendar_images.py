#!/usr/bin/env python3
"""Select, crop, and export pictures for the calendar templates."""

from __future__ import annotations

import argparse
import csv
from dataclasses import dataclass
from datetime import date
from fractions import Fraction
import json
from pathlib import Path
import random
import sys

from PIL import Image, ImageOps
from PyQt6.QtCore import QPointF, QRectF, Qt, pyqtSignal
from PyQt6.QtGui import (
    QColor,
    QCloseEvent,
    QImage,
    QKeySequence,
    QPainter,
    QPen,
    QPixmap,
    QShortcut,
)
from PyQt6.QtWidgets import (
    QApplication,
    QFileDialog,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QStyle,
    QSplitter,
    QVBoxLayout,
    QWidget,
    QSizePolicy,
)


IMAGE_EXTENSIONS = {".bmp", ".gif", ".jpeg", ".jpg", ".png", ".tif", ".tiff", ".webp"}
TARGET_RATIO = 3 / 2
DEFAULT_EXPORT_WIDTH_PIXELS = 1456
WORK_VERSION = 1


def parse_ratio(value: str) -> float:
    """Parse a ratio such as ``3:2`` or ``1.5``."""
    try:
        if ":" in value:
            width, height = value.split(":", 1)
            ratio = float(width) / float(height)
        else:
            ratio = float(value)
    except (ValueError, ZeroDivisionError) as error:
        raise ValueError(f"invalid crop ratio: {value!r}") from error
    if ratio <= 0:
        raise ValueError(f"crop ratio must be positive: {value!r}")
    return ratio


def positive_int(value: str) -> int:
    try:
        integer = int(value)
    except ValueError as error:
        raise argparse.ArgumentTypeError(f"expected a positive integer: {value!r}") from error
    if integer <= 0:
        raise argparse.ArgumentTypeError(f"expected a positive integer: {value!r}")
    return integer


def ratio_text(ratio: float) -> str:
    fraction = Fraction(ratio).limit_denominator(100)
    return f"{fraction.numerator}:{fraction.denominator}"


def suggest_ratio(paths: list[Path]) -> float:
    """Suggest the most common source-image aspect ratio."""
    ratios: dict[tuple[int, int], int] = {}
    for path in paths:
        try:
            with Image.open(path) as image:
                width, height = ImageOps.exif_transpose(image).size
        except (OSError, ValueError):
            continue
        fraction = Fraction(width, height).limit_denominator(20)
        key = (fraction.numerator, fraction.denominator)
        ratios[key] = ratios.get(key, 0) + 1
    if not ratios:
        return TARGET_RATIO
    best = max(ratios, key=ratios.get)
    return best[0] / best[1]


def crop_box_for_drag(
    start: tuple[float, float],
    end: tuple[float, float],
    image_size: tuple[int, int],
    ratio: float = TARGET_RATIO,
) -> tuple[int, int, int, int]:
    """Return a clamped, aspect-ratio-preserving crop box."""
    width, height = image_size
    x0, y0 = start
    x1, y1 = end
    left, right = sorted((x0, x1))
    top, bottom = sorted((y0, y1))
    crop_width = max(1.0, right - left)
    crop_height = max(1.0, bottom - top)

    if crop_width / crop_height > ratio:
        crop_width = crop_height * ratio
    else:
        crop_height = crop_width / ratio

    center_x = (left + right) / 2
    center_y = (top + bottom) / 2
    crop_width = min(crop_width, width)
    crop_height = min(crop_height, height)
    left = max(0, min(width - crop_width, center_x - crop_width / 2))
    top = max(0, min(height - crop_height, center_y - crop_height / 2))
    return round(left), round(top), round(left + crop_width), round(top + crop_height)


def move_crop(
    crop: tuple[int, int, int, int],
    delta: tuple[float, float],
    image_size: tuple[int, int],
) -> tuple[int, int, int, int]:
    """Move a crop box by a delta while keeping it inside the image."""
    left, top, right, bottom = crop
    width, height = right - left, bottom - top
    max_left, max_top = image_size[0] - width, image_size[1] - height
    new_left = max(0, min(max_left, round(left + delta[0])))
    new_top = max(0, min(max_top, round(top + delta[1])))
    return new_left, new_top, new_left + width, new_top + height


def resize_crop(
    crop: tuple[int, int, int, int],
    corner: str,
    point: tuple[float, float],
    image_size: tuple[int, int],
    ratio: float = TARGET_RATIO,
) -> tuple[int, int, int, int]:
    """Resize one crop corner while preserving its aspect ratio."""
    left, top, right, bottom = crop
    x, y = point
    if corner == "top-left":
        anchor = (right, bottom)
        requested_width = anchor[0] - x
        maximum_width = min(anchor[0], anchor[1] * ratio)
        signs = (-1, -1)
    elif corner == "top-right":
        anchor = (left, bottom)
        requested_width = x - anchor[0]
        maximum_width = min(image_size[0] - anchor[0], anchor[1] * ratio)
        signs = (1, -1)
    elif corner == "bottom-left":
        anchor = (right, top)
        requested_width = anchor[0] - x
        maximum_width = min(anchor[0], (image_size[1] - anchor[1]) * ratio)
        signs = (-1, 1)
    else:
        anchor = (left, top)
        requested_width = x - anchor[0]
        maximum_width = min(image_size[0] - anchor[0], (image_size[1] - anchor[1]) * ratio)
        signs = (1, 1)

    minimum_width = min(maximum_width, max(1, round(image_size[1] * ratio / 20)))
    width = max(minimum_width, min(maximum_width, requested_width))
    height = width / ratio
    result_left = anchor[0] + signs[0] * width if signs[0] < 0 else anchor[0]
    result_top = anchor[1] + signs[1] * height if signs[1] < 0 else anchor[1]
    result_right = anchor[0] if signs[0] < 0 else anchor[0] + width
    result_bottom = anchor[1] if signs[1] < 0 else anchor[1] + height
    return round(result_left), round(result_top), round(result_right), round(result_bottom)


def read_week_codes(calendar_data: Path | None, year: int) -> list[str]:
    """Read week codes from calendar_data.csv, or create a year's 52 slots."""
    if calendar_data:
        with calendar_data.open(newline="", encoding="utf-8") as stream:
            return [row["code"] for row in csv.DictReader(stream) if row.get("code")]
    return [f"{year}-{week:02d}" for week in range(1, 53)]


def read_project_ratio(path: Path) -> float | None:
    """Read a saved project ratio, returning ``None`` for legacy projects."""
    with path.open(encoding="utf-8") as stream:
        state = json.load(stream)
    if "ratio" not in state:
        return None
    return parse_ratio(str(state["ratio"]))


def read_project_export_width(path: Path) -> int | None:
    """Read a saved export width, returning ``None`` for legacy projects."""
    with path.open(encoding="utf-8") as stream:
        state = json.load(stream)
    if "export_width_pixels" not in state:
        return None
    width = int(state["export_width_pixels"])
    if width <= 0:
        raise ValueError("export width must be positive")
    return width


def export_dimensions(width: int, ratio: float) -> tuple[int, int]:
    if width <= 0:
        raise ValueError("export width must be positive")
    return width, max(1, round(width / ratio))


def image_paths(directories: list[Path], extra_paths: list[Path] | None = None) -> list[Path]:
    """Find supported images recursively, preserving a stable order."""
    paths = {
        path.resolve()
        for directory in directories
        if directory.is_dir()
        for path in directory.rglob("*")
        if path.is_file() and path.suffix.lower() in IMAGE_EXTENSIONS
    }
    paths.update(path.resolve() for path in (extra_paths or []) if path.is_file())
    return sorted(paths, key=lambda path: str(path).lower())


def pil_to_pixmap(image: Image.Image) -> QPixmap:
    rgba = image.convert("RGBA")
    data = rgba.tobytes("raw", "RGBA")
    qimage = QImage(data, rgba.width, rgba.height, QImage.Format.Format_RGBA8888).copy()
    return QPixmap.fromImage(qimage)


@dataclass
class WorkImage:
    path: Path
    output_name: str
    crop: tuple[int, int, int, int] | None = None
    custom_crop: bool = False


class CropCanvas(QWidget):
    crop_changed = pyqtSignal(tuple)

    def __init__(self, ratio: float = TARGET_RATIO) -> None:
        super().__init__()
        self.setMinimumSize(400, 300)
        self.setSizePolicy(
            QSizePolicy.Policy.Expanding,
            QSizePolicy.Policy.Expanding,
        )
        self.setMouseTracking(True)
        self.image: Image.Image | None = None
        self.pixmap: QPixmap | None = None
        self.crop: tuple[int, int, int, int] | None = None
        self.ratio = ratio
        self.zoom = 1.0
        self.image_rect = QRectF()
        self.drag_mode: str | None = None
        self.drag_start = QPointF()
        self.drag_crop: tuple[int, int, int, int] | None = None
        self.handle_size = 12

    def set_image(
        self,
        image: Image.Image | None,
        crop: tuple[int, int, int, int] | None,
    ) -> None:
        self.image = image
        self.pixmap = pil_to_pixmap(image) if image else None
        self.crop = crop
        self.zoom = 1.0
        self._fit_zoom()
        self.update()

    def set_ratio(self, ratio: float) -> None:
        self.ratio = ratio
        self.update()

    def zoom_by(self, factor: float) -> None:
        self.zoom = max(0.05, min(10.0, self.zoom * factor))
        self.update()

    def reset_zoom(self) -> None:
        self._fit_zoom()
        self.update()

    def _fit_zoom(self) -> None:
        if not self.image:
            return
        available_width = max(1, self.width() - 24)
        available_height = max(1, self.height() - 24)
        self.zoom = min(
            available_width / self.image.width,
            available_height / self.image.height,
        )

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        if self.image:
            self._fit_zoom()
            self.update()

    def wheelEvent(self, event) -> None:
        if not self.image:
            return
        factor = 1.15 if event.angleDelta().y() > 0 else 1 / 1.15
        self.zoom = max(0.05, min(10.0, self.zoom * factor))
        self.update()

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor("#303030"))
        if not self.image or not self.pixmap:
            painter.setPen(QColor("#dddddd"))
            painter.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, "Select an image")
            return

        width = self.image.width * self.zoom
        height = self.image.height * self.zoom
        self.image_rect = QRectF(
            (self.width() - width) / 2,
            (self.height() - height) / 2,
            width,
            height,
        )
        painter.drawPixmap(self.image_rect, self.pixmap, QRectF(self.pixmap.rect()))

        if self.crop:
            crop_rect = self._image_to_widget(self.crop)
            painter.setPen(QPen(QColor("#ffcc00"), 2))
            painter.drawRect(crop_rect)
            painter.setBrush(QColor("#ffcc00"))
            for point in self._handles(crop_rect).values():
                painter.drawRect(
                    QRectF(
                        point.x() - self.handle_size / 2,
                        point.y() - self.handle_size / 2,
                        self.handle_size,
                        self.handle_size,
                    )
                )

    def _image_to_widget(self, crop: tuple[int, int, int, int]) -> QRectF:
        left, top, right, bottom = crop
        return QRectF(
            self.image_rect.left() + left * self.zoom,
            self.image_rect.top() + top * self.zoom,
            (right - left) * self.zoom,
            (bottom - top) * self.zoom,
        )

    def _widget_to_image(self, point: QPointF) -> tuple[float, float]:
        return (
            (point.x() - self.image_rect.left()) / self.zoom,
            (point.y() - self.image_rect.top()) / self.zoom,
        )

    def _handles(self, rect: QRectF) -> dict[str, QPointF]:
        return {
            "top-left": rect.topLeft(),
            "top-right": rect.topRight(),
            "bottom-left": rect.bottomLeft(),
            "bottom-right": rect.bottomRight(),
        }

    def _handle_at(self, point: QPointF) -> str | None:
        if not self.crop:
            return None
        for name, handle in self._handles(self._image_to_widget(self.crop)).items():
            if abs(point.x() - handle.x()) <= self.handle_size and abs(point.y() - handle.y()) <= self.handle_size:
                return name
        return None

    def mousePressEvent(self, event) -> None:
        if not self.image or not self.crop:
            return
        self.drag_start = event.position()
        self.drag_crop = self.crop
        handle = self._handle_at(event.position())
        if event.button() == Qt.MouseButton.RightButton and self._image_to_widget(self.crop).contains(event.position()):
            self.drag_mode = "move"
        elif event.button() == Qt.MouseButton.LeftButton and handle:
            self.drag_mode = handle
        else:
            self.drag_mode = None

    def mouseMoveEvent(self, event) -> None:
        if not self.drag_mode or not self.image or not self.drag_crop:
            return
        start = self._widget_to_image(self.drag_start)
        current = self._widget_to_image(event.position())
        if self.drag_mode == "move":
            crop = move_crop(
                self.drag_crop,
                (current[0] - start[0], current[1] - start[1]),
                self.image.size,
            )
        else:
            crop = resize_crop(self.drag_crop, self.drag_mode, current, self.image.size, self.ratio)
        self.crop = crop
        self.crop_changed.emit(crop)
        self.update()

    def mouseReleaseEvent(self, _event) -> None:
        self.drag_mode = None
        self.drag_crop = None


class CropperWindow(QMainWindow):
    def __init__(
        self,
        input_dirs: list[Path],
        output_dir: Path,
        week_codes: list[str],
        work_path: Path | None = None,
        ratio: float = TARGET_RATIO,
        export_width_pixels: int = DEFAULT_EXPORT_WIDTH_PIXELS,
    ) -> None:
        super().__init__()
        self.setWindowTitle("Calendar image cropper")
        self.resize(1400, 800)
        self.input_dirs = [path.resolve() for path in input_dirs]
        self.output_dir = output_dir.resolve()
        self.week_codes = week_codes
        self.work_path = work_path
        self.ratio = ratio
        self.export_width_pixels = export_width_pixels
        self.extra_paths: list[Path] = []
        self.available_paths: list[Path] = []
        self.items: list[WorkImage] = []
        self.pending_crops: dict[Path, tuple[int, int, int, int]] = {}
        self.regions_dirty = False
        self.current_path: Path | None = None
        self.current_image: Image.Image | None = None
        self._build_ui()
        self._install_shortcuts()
        self._refresh_available()
        self._refresh_selected()
        if work_path and work_path.is_file():
            self.load_work(work_path)

    def _build_ui(self) -> None:
        toolbar_widget = QWidget()
        toolbar_widget.setFixedHeight(42)
        toolbar = QHBoxLayout(toolbar_widget)
        toolbar.setContentsMargins(0, 0, 0, 0)
        toolbar.setSpacing(6)
        for label, callback in (
            ("Add folders", self.add_folders),
            ("Add files", self.add_files),
            ("Output folder", self.choose_output_dir),
            ("Crop ratio", self.choose_ratio),
            ("Export width", self.choose_export_width),
            ("Load project", self.choose_load_work),
            ("Save project", self.choose_save_work),
            ("Save pictures", self.save_all),
        ):
            button = QPushButton(label)
            button.clicked.connect(callback)
            toolbar.addWidget(button)
        toolbar.addStretch()
        hint = QLabel("Wheel: zoom | Right-drag: move | Drag corners: resize")
        hint.setStyleSheet("color: #666;")
        toolbar.addWidget(hint)
        self.ratio_label = QLabel()
        toolbar.addWidget(self.ratio_label)
        self.export_width_label = QLabel()
        toolbar.addWidget(self.export_width_label)
        self._refresh_ratio_label()
        self._refresh_export_width_label()

        self.available_list = QListWidget()
        self.available_list.currentItemChanged.connect(self.available_selected)
        self.available_list.itemDoubleClicked.connect(lambda _item: self.add_selected())
        self.selected_list = QListWidget()
        self.selected_list.currentItemChanged.connect(self.selected_changed)
        self.crop_canvas = CropCanvas(self.ratio)
        self.crop_canvas.crop_changed.connect(self.crop_changed)

        available_panel = QWidget()
        available_layout = QVBoxLayout(available_panel)
        available_layout.addWidget(QLabel("Available pictures"))
        available_layout.addWidget(self.available_list)
        add_button = QPushButton("Add selected")
        add_button.clicked.connect(self.add_selected)
        available_layout.addWidget(add_button)

        selected_panel = QWidget()
        selected_layout = QVBoxLayout(selected_panel)
        self.selected_label = QLabel()
        selected_layout.addWidget(self.selected_label)
        selected_layout.addWidget(self.selected_list)
        selected_buttons = QHBoxLayout()
        for label, callback in (
            ("Remove", self.remove_selected),
            ("Up", lambda: self.move_selected(-1)),
            ("Down", lambda: self.move_selected(1)),
            ("Random", self.randomize_selected),
        ):
            button = QPushButton(label)
            button.clicked.connect(callback)
            selected_buttons.addWidget(button)
        selected_layout.addLayout(selected_buttons)

        crop_panel = QWidget()
        crop_layout = QVBoxLayout(crop_panel)
        crop_layout.addWidget(QLabel("Crop preview"))
        crop_layout.addWidget(self.crop_canvas)

        panes = QSplitter(Qt.Orientation.Horizontal)
        panes.addWidget(available_panel)
        panes.addWidget(selected_panel)
        panes.addWidget(crop_panel)
        panes.setStretchFactor(0, 1)
        panes.setStretchFactor(1, 1)
        panes.setStretchFactor(2, 2)
        panes.setSizes([400, 400, 800])

        central = QWidget()
        layout = QVBoxLayout(central)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(8)
        layout.addWidget(toolbar_widget, 0)
        layout.addWidget(panes, 1)
        self.setCentralWidget(central)

    def _install_shortcuts(self) -> None:
        shortcuts = (
            ("Return", self.add_selected),
            ("Enter", self.add_selected),
            ("Delete", self.remove_selected),
            ("Ctrl+Up", lambda: self.move_selected(-1)),
            ("Ctrl+Down", lambda: self.move_selected(1)),
            ("Ctrl+S", self.save_work),
            ("Ctrl+Shift+S", self.save_all),
            ("Ctrl+O", self.choose_load_work),
            ("+", lambda: self.crop_canvas.zoom_by(1.15)),
            ("-", lambda: self.crop_canvas.zoom_by(1 / 1.15)),
            ("0", self.crop_canvas.reset_zoom),
            ("R", self.reset_current_crop),
        )
        self.shortcuts = []
        for sequence, callback in shortcuts:
            shortcut = QShortcut(QKeySequence(sequence), self)
            shortcut.activated.connect(callback)
            self.shortcuts.append(shortcut)

    def _refresh_available(self) -> None:
        current = self.current_path
        self.available_paths = image_paths(self.input_dirs, self.extra_paths)
        self.available_list.clear()
        for path in self.available_paths:
            item = QListWidgetItem(path.name)
            item.setToolTip(str(path))
            item.setData(Qt.ItemDataRole.UserRole, str(path))
            self._set_available_indicator(item, path)
            self.available_list.addItem(item)
        self._select_path(self.available_list, current)

    def _set_available_indicator(self, item: QListWidgetItem, path: Path) -> None:
        work_image = self.work_image(path)
        if work_image:
            item.setIcon(self.style().standardIcon(QStyle.StandardPixmap.SP_DialogApplyButton))
            item.setToolTip(f"{path}\nIncluded as {work_image.output_name}")
        elif path in self.pending_crops:
            item.setIcon(self.style().standardIcon(QStyle.StandardPixmap.SP_MessageBoxWarning))
            item.setToolTip(f"{path}\nCrop edited but not included")
        else:
            item.setIcon(self.style().standardIcon(QStyle.StandardPixmap.SP_FileIcon))
            item.setToolTip(str(path))

    def _update_available_indicator(self, path: Path) -> None:
        for index in range(self.available_list.count()):
            item = self.available_list.item(index)
            if Path(item.data(Qt.ItemDataRole.UserRole)) == path:
                self._set_available_indicator(item, path)
                return

    def _refresh_selected(self) -> None:
        current = self.current_path
        self.selected_label.setText(f"Chosen pictures ({len(self.items)}/{len(self.week_codes)})")
        self.selected_list.clear()
        for work_image in self.items:
            item = QListWidgetItem(f"{work_image.output_name}  ←  {work_image.path.name}")
            item.setToolTip(str(work_image.path))
            item.setData(Qt.ItemDataRole.UserRole, str(work_image.path))
            self.selected_list.addItem(item)
        self._select_path(self.selected_list, current)

    @staticmethod
    def _select_path(widget: QListWidget, path: Path | None) -> None:
        if not path:
            return
        for index in range(widget.count()):
            if Path(widget.item(index).data(Qt.ItemDataRole.UserRole)) == path:
                widget.setCurrentRow(index)
                return

    def add_folders(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "Add image folder")
        if folder:
            self.input_dirs.append(Path(folder).resolve())
            self._refresh_available()

    def add_files(self) -> None:
        files, _ = QFileDialog.getOpenFileNames(
            self,
            "Add images",
            filter="Images (*.bmp *.gif *.jpeg *.jpg *.png *.tif *.tiff *.webp)",
        )
        if files:
            self.extra_paths.extend(Path(path).resolve() for path in files)
            self._refresh_available()

    def choose_output_dir(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "Choose output folder", str(self.output_dir))
        if folder:
            self.output_dir = Path(folder).resolve()
            self.statusBar().showMessage(f"Output folder: {self.output_dir}", 5000)

    def _refresh_ratio_label(self) -> None:
        self.ratio_label.setText(f"Crop ratio: {ratio_text(self.ratio)}")

    def _refresh_export_width_label(self) -> None:
        self.export_width_label.setText(f"Export width: {self.export_width_pixels}px")

    def choose_export_width(self) -> None:
        width, accepted = QInputDialog.getInt(
            self,
            "Export width",
            "Width in pixels for exported images:",
            value=self.export_width_pixels,
            min=1,
            max=100000,
        )
        if accepted and width != self.export_width_pixels:
            self.export_width_pixels = width
            self.regions_dirty = True
            self._refresh_export_width_label()

    def choose_ratio(self) -> None:
        value, accepted = QInputDialog.getText(
            self,
            "Crop ratio",
            "Enter the crop ratio (for example 3:2):",
            text=ratio_text(self.ratio),
        )
        if not accepted:
            return
        try:
            ratio = parse_ratio(value)
        except ValueError as error:
            QMessageBox.warning(self, "Invalid crop ratio", str(error))
            return
        self.set_ratio(ratio)

    def set_ratio(self, ratio: float, *, ask_before_reset: bool = True) -> bool:
        if ratio == self.ratio:
            return True
        if ask_before_reset and self.has_custom_crops():
            answer = QMessageBox.question(
                self,
                "Reset custom crops?",
                "Changing the crop ratio requires resetting custom crop regions. Continue?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if answer != QMessageBox.StandardButton.Yes:
                return False
        self.ratio = ratio
        self.crop_canvas.set_ratio(ratio)
        self.pending_crops.clear()
        for item in self.items:
            item.custom_crop = False
            item.crop = self._default_crop_for_path(item.path)
        self.regions_dirty = True
        self._refresh_ratio_label()
        if self.current_path:
            self.show_path(self.current_path)
        return True

    def has_custom_crops(self) -> bool:
        return any(item.custom_crop for item in self.items) or bool(self.pending_crops)

    def available_selected(self, current: QListWidgetItem | None, _previous) -> None:
        if current:
            self.show_path(Path(current.data(Qt.ItemDataRole.UserRole)))

    def selected_changed(self, current: QListWidgetItem | None, _previous) -> None:
        if current:
            self.show_path(Path(current.data(Qt.ItemDataRole.UserRole)))

    def show_path(self, path: Path) -> None:
        try:
            image = ImageOps.exif_transpose(Image.open(path))
        except (OSError, ValueError) as error:
            QMessageBox.warning(self, "Cannot open image", f"{path}\n\n{error}")
            return
        self.current_path = path
        self.current_image = image
        work_image = self.work_image(path)
        crop = (
            work_image.crop
            if work_image and work_image.crop
            else self.pending_crops.get(path, self.default_crop(image, self.ratio))
        )
        if work_image and work_image.crop is None:
            work_image.crop = crop
        self.crop_canvas.set_image(image, crop)
        self._select_path(self.available_list, path)
        if work_image:
            self._select_path(self.selected_list, path)
        else:
            self.selected_list.clearSelection()

    @staticmethod
    def default_crop(
        image: Image.Image, ratio: float = TARGET_RATIO
    ) -> tuple[int, int, int, int]:
        return crop_box_for_drag((0, 0), image.size, image.size, ratio)

    def _default_crop_for_path(self, path: Path) -> tuple[int, int, int, int]:
        return self._default_crop_for_path_with_ratio(path, self.ratio)

    def _default_crop_for_path_with_ratio(
        self, path: Path, ratio: float
    ) -> tuple[int, int, int, int]:
        with Image.open(path) as source:
            return self.default_crop(ImageOps.exif_transpose(source), ratio)

    def work_image(self, path: Path) -> WorkImage | None:
        return next((item for item in self.items if item.path == path), None)

    def add_selected(self) -> None:
        item = self.available_list.currentItem()
        if not item:
            return
        path = Path(item.data(Qt.ItemDataRole.UserRole))
        if self.work_image(path):
            return
        index = len(self.items)
        if index >= len(self.week_codes):
            QMessageBox.warning(self, "No free slots", "All calendar week slots are already chosen.")
            return
        image = WorkImage(path, f"week-{self.week_codes[index]}.jpg")
        try:
            with Image.open(path) as source:
                pending_crop = self.pending_crops.pop(path, None)
                image.crop = pending_crop or self.default_crop(
                    ImageOps.exif_transpose(source), self.ratio
                )
                image.custom_crop = pending_crop is not None
        except OSError as error:
            QMessageBox.warning(self, "Cannot open image", f"{path}\n\n{error}")
            return
        self.items.append(image)
        self._refresh_selected()
        self._update_available_indicator(path)
        self.show_path(path)

    def remove_selected(self) -> None:
        item = self.selected_list.currentItem()
        if not item:
            return
        path = Path(item.data(Qt.ItemDataRole.UserRole))
        removed = self.work_image(path)
        if removed and removed.custom_crop and removed.crop:
            self.pending_crops[path] = removed.crop
            self.regions_dirty = True
        self.items = [work_image for work_image in self.items if work_image.path != path]
        self._renumber_outputs()
        self._refresh_selected()
        self._update_available_indicator(path)

    def move_selected(self, direction: int) -> None:
        row = self.selected_list.currentRow()
        new_row = row + direction
        if row < 0 or not 0 <= new_row < len(self.items):
            return
        self.items[row], self.items[new_row] = self.items[new_row], self.items[row]
        self._renumber_outputs()
        self._refresh_selected()
        self.selected_list.setCurrentRow(new_row)

    def randomize_selected(self) -> None:
        if len(self.items) < 2:
            return
        current_path = self.current_path
        random.shuffle(self.items)
        self._renumber_outputs()
        self._refresh_selected()
        if current_path:
            self._select_path(self.selected_list, current_path)

    def _renumber_outputs(self) -> None:
        for index, item in enumerate(self.items):
            item.output_name = f"week-{self.week_codes[index]}.jpg"

    def crop_changed(self, crop: tuple[int, int, int, int]) -> None:
        if self.current_path:
            work_image = self.work_image(self.current_path)
            if work_image:
                work_image.crop = crop
                work_image.custom_crop = True
            else:
                self.pending_crops[self.current_path] = crop
            self.regions_dirty = True
            self._update_available_indicator(self.current_path)

    def reset_current_crop(self) -> None:
        if not self.current_path or not self.current_image:
            return
        crop = self.default_crop(self.current_image, self.ratio)
        work_image = self.work_image(self.current_path)
        if work_image:
            work_image.crop = crop
            work_image.custom_crop = False
        else:
            self.pending_crops.pop(self.current_path, None)
        self.regions_dirty = True
        self.crop_canvas.set_image(self.current_image, crop)
        self._update_available_indicator(self.current_path)

    def choose_load_work(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Load work", filter="JSON work files (*.json)")
        if path:
            self.load_work(Path(path))

    def choose_save_work(self) -> bool:
        path, _ = QFileDialog.getSaveFileName(
            self, "Save project", filter="JSON project files (*.json)"
        )
        if path:
            return self.save_work(Path(path))
        return False

    def save_work(self, path: Path | None = None) -> bool:
        path = path or self.work_path
        if not path:
            return self.choose_save_work()
        state = {
            "version": WORK_VERSION,
            "ratio": self.ratio,
            "export_width_pixels": self.export_width_pixels,
            "input_dirs": [str(directory) for directory in self.input_dirs],
            "extra_paths": [str(path) for path in self.extra_paths],
            "pending_crops": {
                str(path): list(crop) for path, crop in self.pending_crops.items()
            },
            "output_dir": str(self.output_dir),
            "week_codes": self.week_codes,
            "images": [
                {
                    "path": str(item.path),
                    "output_name": item.output_name,
                    "crop": list(item.crop) if item.crop else None,
                    "custom_crop": item.custom_crop,
                }
                for item in self.items
            ],
        }
        try:
            path.write_text(
                json.dumps(state, indent=2, ensure_ascii=False) + "\n",
                encoding="utf-8",
            )
        except OSError as error:
            QMessageBox.critical(self, "Cannot save project", f"{path}\n\n{error}")
            return False
        self.work_path = path
        self.regions_dirty = False
        self.statusBar().showMessage(f"Saved work to {path}", 5000)
        return True

    def load_work(self, path: Path) -> None:
        try:
            state = json.loads(path.read_text(encoding="utf-8"))
            if state.get("version") != WORK_VERSION:
                raise ValueError(f"unsupported work version: {state.get('version')}")
            saved_ratio = parse_ratio(str(state.get("ratio", ratio_text(self.ratio))))
            saved_export_width = int(
                state.get("export_width_pixels", self.export_width_pixels)
            )
            if saved_export_width <= 0:
                raise ValueError("export width must be positive")
            saved_input_dirs = [Path(directory).resolve() for directory in state["input_dirs"]]
            saved_output_dir = Path(state["output_dir"]).expanduser().resolve()
            saved_extra_paths = [
                Path(path).expanduser().resolve() for path in state.get("extra_paths", [])
            ]
            saved_pending_crops = {
                Path(path).expanduser().resolve(): tuple(crop)
                for path, crop in state.get("pending_crops", {}).items()
            }
            saved_week_codes = state.get("week_codes", self.week_codes)
            saved_items = [
                WorkImage(
                    Path(item["path"]).expanduser().resolve(),
                    item["output_name"],
                    tuple(item["crop"]) if item.get("crop") else None,
                    bool(item.get("custom_crop", False)),
                )
                for item in state["images"]
            ]
            referenced_paths = [
                item.path for item in saved_items
            ] + list(saved_pending_crops) + saved_extra_paths
            saved_input_dirs.extend(
                path.parent
                for path in referenced_paths
                if path.parent.is_dir()
            )
            saved_input_dirs = list(dict.fromkeys(saved_input_dirs))
            legacy_items = state.get("images", [])
            if legacy_items and "custom_crop" not in legacy_items[0]:
                for item in saved_items:
                    if item.crop is None:
                        continue
                    try:
                        item.custom_crop = item.crop != self._default_crop_for_path_with_ratio(
                            item.path, saved_ratio
                        )
                    except OSError:
                        item.custom_crop = True
            has_custom = any(item.custom_crop for item in saved_items) or bool(saved_pending_crops)
            if saved_ratio != self.ratio and has_custom:
                answer = QMessageBox.question(
                    self,
                    "Reset custom crops?",
                    (
                        f"This project uses {ratio_text(saved_ratio)}, while the current ratio is "
                        f"{ratio_text(self.ratio)}. Reset custom crops to load it?"
                    ),
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                    QMessageBox.StandardButton.No,
                )
                if answer != QMessageBox.StandardButton.Yes:
                    return
            self.input_dirs = saved_input_dirs
            self.output_dir = saved_output_dir
            self.export_width_pixels = saved_export_width
            self.extra_paths = saved_extra_paths
            self.pending_crops = saved_pending_crops
            self.week_codes = saved_week_codes
            if saved_ratio != self.ratio:
                self.ratio = saved_ratio
                self.crop_canvas.set_ratio(saved_ratio)
                self._refresh_ratio_label()
                self.pending_crops.clear()
                for item in saved_items:
                    item.custom_crop = False
                    item.crop = None
            self.items = saved_items
            self.work_path = path
            self.regions_dirty = False
            self._refresh_export_width_label()
            self._refresh_available()
            self._refresh_selected()
            if self.items:
                self.show_path(self.items[0].path)
            self.statusBar().showMessage(f"Loaded work from {path}", 5000)
        except (OSError, KeyError, TypeError, ValueError, json.JSONDecodeError) as error:
            QMessageBox.critical(self, "Cannot load work", f"{path}\n\n{error}")

    def save_all(self) -> None:
        if not self.items:
            QMessageBox.warning(self, "Nothing to save", "Choose at least one picture first.")
            return
        self.output_dir.mkdir(parents=True, exist_ok=True)
        try:
            for item in self.items:
                with Image.open(item.path) as source:
                    image = ImageOps.exif_transpose(source)
                    crop = item.crop or self.default_crop(image, self.ratio)
                    cropped = image.crop(crop)
                    size = export_dimensions(self.export_width_pixels, self.ratio)
                    cropped.resize(size, Image.Resampling.LANCZOS).convert("RGB").save(
                        self.output_dir / item.output_name, quality=95
                    )
        except OSError as error:
            QMessageBox.critical(self, "Cannot save images", str(error))
            return
        self.statusBar().showMessage(f"Saved {len(self.items)} picture(s) to {self.output_dir}", 5000)

    def closeEvent(self, event: QCloseEvent) -> None:
        if not self.regions_dirty:
            event.accept()
            return
        dialog = QMessageBox(self)
        dialog.setWindowTitle("Unsaved crop regions")
        dialog.setText("There are crop-region changes that have not been saved.")
        save_button = dialog.addButton(
            "Save project", QMessageBox.ButtonRole.AcceptRole
        )
        dialog.addButton("Discard", QMessageBox.ButtonRole.DestructiveRole)
        cancel_button = dialog.addButton("Cancel", QMessageBox.ButtonRole.RejectRole)
        dialog.exec()
        clicked = dialog.clickedButton()
        if clicked is save_button:
            if self.save_work():
                event.accept()
            else:
                event.ignore()
        elif clicked is cancel_button:
            event.ignore()
        else:
            event.accept()


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", nargs="*", type=Path, help="directories containing source pictures")
    parser.add_argument("--output", type=Path, default=Path("images"), help="output directory")
    parser.add_argument("--calendar-data", type=Path, help="calendar_data.csv defining week slots")
    parser.add_argument("--year", type=int, default=date.today().year, help="year when no CSV is given")
    parser.add_argument(
        "--work",
        "--project",
        dest="work",
        type=Path,
        help="load a saved work/project JSON file at startup",
    )
    parser.add_argument("--ratio", type=parse_ratio, help="crop ratio, for example 3:2")
    parser.add_argument(
        "--export-width",
        type=positive_int,
        default=DEFAULT_EXPORT_WIDTH_PIXELS,
        help=f"export width in pixels (default: {DEFAULT_EXPORT_WIDTH_PIXELS})",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    input_dirs = [path for path in args.source if path.is_dir()]
    if args.source and not input_dirs:
        raise SystemExit("none of the source paths are directories")
    week_codes = read_week_codes(args.calendar_data, args.year)
    app = QApplication(sys.argv)
    if args.work and args.work.is_file():
        try:
            initial_ratio = read_project_ratio(args.work)
        except (OSError, ValueError, json.JSONDecodeError) as error:
            raise SystemExit(f"cannot read project ratio from {args.work}: {error}") from error
    else:
        initial_ratio = None
    initial_ratio = initial_ratio or args.ratio or suggest_ratio(image_paths(input_dirs))
    if args.work is None and args.ratio is None:
        value, accepted = QInputDialog.getText(
            None,
            "Crop ratio",
            "Suggested crop ratio based on the input images (you can change it):",
            text=ratio_text(initial_ratio),
        )
        if accepted:
            try:
                initial_ratio = parse_ratio(value)
            except ValueError as error:
                QMessageBox.warning(None, "Invalid crop ratio", str(error))
    if args.work and args.work.is_file():
        try:
            initial_export_width = (
                read_project_export_width(args.work) or args.export_width
            )
        except (OSError, ValueError, json.JSONDecodeError) as error:
            raise SystemExit(
                f"cannot read project export width from {args.work}: {error}"
            ) from error
    else:
        initial_export_width = args.export_width
    window = CropperWindow(
        input_dirs,
        args.output,
        week_codes,
        args.work,
        initial_ratio,
        initial_export_width,
    )
    window.show()
    raise SystemExit(app.exec())


if __name__ == "__main__":
    main()
