#!/usr/bin/env python3
"""Assign manual PDF pages and generate a calendar booklet."""

from __future__ import annotations

import argparse
import csv
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QCloseEvent, QPixmap
from PyQt6.QtWidgets import (
    QApplication,
    QFileDialog,
    QFormLayout,
    QLineEdit,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QSplitter,
    QVBoxLayout,
    QWidget,
)


WORK_VERSION = 2
SUPPORTED_WORK_VERSIONS = {1, 2}
DEFAULT_PDFJAM = "pdfjam"
DEFAULT_INKSCAPE = "inkscape"
DEFAULT_INKEX_PATH = "/usr/share/inkscape/extensions"


def default_generator_path() -> str:
    candidates = [
        Path.home() / ".config/inkscape/extensions/generator/generator.py",
        Path(__file__).resolve().parent.parent / "inkscape_generator/generator.py",
    ]
    for candidate in candidates:
        if candidate.is_file():
            return str(candidate)
    return str(candidates[0])


DEFAULT_GENERATOR = default_generator_path()


def read_calendar_page_range(path: Path) -> tuple[int, int]:
    """Return the first and last generated page numbers from calendar data."""
    with path.open(newline="", encoding="utf-8") as stream:
        reader = csv.DictReader(stream)
        if not reader.fieldnames or not {"page_left", "page_right"} <= set(reader.fieldnames):
            raise ValueError("calendar data must contain page_left and page_right columns")
        pages = []
        for row in reader:
            for name in ("page_left", "page_right"):
                try:
                    pages.append(int(row[name]))
                except (KeyError, TypeError, ValueError) as error:
                    raise ValueError(f"invalid {name} value in calendar data") from error
    if not pages:
        raise ValueError("calendar data contains no pages")
    return min(pages), max(pages)


def required_page_numbers(first_page: int, last_page: int) -> list[int]:
    """Return the page slots outside the generated calendar pages."""
    required_last = ((last_page + 3) // 4) * 4
    return list(range(1, first_page)) + list(range(last_page + 1, required_last + 1))


def generated_page_numbers(first_page: int, last_page: int) -> list[int]:
    return list(range(first_page, last_page + 1))


def generator_command(
    generator: str,
    template: Path,
    calendar_data: Path,
    output_pattern: str,
    extra_replacement: str = "",
    python_executable: str | None = None,
) -> list[str]:
    return [
        python_executable or sys.executable,
        generator,
        f"--data-file={calendar_data}",
        "--var-type=name",
        f"--extra-vars={extra_replacement}",
        "--format=pdf",
        f"--output-pattern={output_pattern}",
        str(template),
    ]


def generated_pdf_path(directory: Path, page: int) -> Path:
    """Find the generator's padded or unpadded output filename."""
    padded = directory / f"p{page:03d}-gen.pdf"
    if padded.is_file():
        return padded
    return directory / f"p{page}-gen.pdf"


def project_data(
    calendar_data: Path,
    pages: dict[int, Path | None],
    pdfjam: str,
    inkscape: str,
    extra_trailing_pages: int = 0,
    template_even: str = "",
    template_odd: str = "",
    generator: str = DEFAULT_GENERATOR,
    inkex_path: str = DEFAULT_INKEX_PATH,
    extra_replacement: str = "",
) -> dict:
    return {
        "version": WORK_VERSION,
        "calendar_data": str(calendar_data),
        "pages": {str(page): str(path) for page, path in sorted(pages.items())},
        "pdfjam": pdfjam,
        "inkscape": inkscape,
        "extra_trailing_pages": extra_trailing_pages,
        "template_even": template_even,
        "template_odd": template_odd,
        "generator": generator,
        "inkex_path": inkex_path,
        "extra_replacement": extra_replacement,
    }


def write_project(path: Path, data: dict) -> None:
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")


def preview_command(inkscape: str, source: Path, output: Path) -> list[str]:
    """Build an Inkscape command that renders the first PDF page."""
    return [
        inkscape,
        str(source),
        "--export-type=png",
        "--export-background=white",
        "--export-background-opacity=1",
        f"--export-filename={output}",
    ]


def read_project(path: Path) -> dict:
    data = json.loads(path.read_text(encoding="utf-8"))
    if data.get("version") not in SUPPORTED_WORK_VERSIONS:
        raise ValueError(f"unsupported project version: {data.get('version')!r}")
    return data


class PdfBuilder(QMainWindow):
    def __init__(
        self,
        calendar_data: Path | None = None,
        project_path: Path | None = None,
    ) -> None:
        super().__init__()
        self.setWindowTitle("Calendar PDF builder[*]")
        self.project_path = project_path
        self.calendar_data: Path | None = None
        self.pages: dict[int, Path] = {}
        self.generated_pages: dict[int, Path] = {}
        self.extra_trailing_pages = 0
        self.pdfjam = DEFAULT_PDFJAM
        self.inkscape = DEFAULT_INKSCAPE
        self.template_even = ""
        self.template_odd = ""
        self.generator = DEFAULT_GENERATOR
        self.inkex_path = DEFAULT_INKEX_PATH
        self.extra_replacement = ""
        self.preview_path: Path | None = None
        self._temporary_directory = tempfile.TemporaryDirectory(prefix="calendar-pdf-")
        self._build_ui()
        if project_path:
            self.load_project(project_path)
        elif calendar_data:
            self.set_calendar_data(calendar_data)
        else:
            self._update_page_list()

    def _build_ui(self) -> None:
        self.page_list = QListWidget()
        self.page_list.currentItemChanged.connect(self._page_changed)
        self.preview = QLabel("Select a page with an assigned PDF to preview it.")
        self.preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.preview.setMinimumSize(420, 420)
        self.preview.setStyleSheet("background: #eeeeee;")

        add_page = QPushButton("Add PDF to page")
        add_page.clicked.connect(self.add_page_file)
        add_four = QPushButton("Add 4 pages")
        add_four.clicked.connect(self.add_four_pages)
        remove_four = QPushButton("Remove last 4 pages")
        remove_four.clicked.connect(self.remove_four_pages)
        load_project = QPushButton("Load project")
        load_project.clicked.connect(self.choose_project)
        save_project = QPushButton("Save project")
        save_project.clicked.connect(self.save_project_as)
        choose_data = QPushButton("Open calendar data")
        choose_data.clicked.connect(self.choose_calendar_data)
        self.preview_button = QPushButton("Generate preview")
        self.preview_button.clicked.connect(self.generate_preview)
        self.final_button = QPushButton("Generate final")
        self.final_button.clicked.connect(self.generate_final)

        controls = QVBoxLayout()
        for button in (
            choose_data,
            add_page,
            add_four,
            remove_four,
            load_project,
            save_project,
            self.preview_button,
            self.final_button,
        ):
            controls.addWidget(button)
        controls.addStretch()
        form = QFormLayout()
        self.calendar_label = QLabel("No calendar data")
        self.pdfjam_edit = QLineEdit(self.pdfjam)
        self.inkscape_edit = QLineEdit(self.inkscape)
        self.template_even_edit = QLineEdit(self.template_even)
        self.template_odd_edit = QLineEdit(self.template_odd)
        self.generator_edit = QLineEdit(self.generator)
        self.inkex_path_edit = QLineEdit(self.inkex_path)
        self.pdfjam_edit.editingFinished.connect(self._tools_changed)
        self.inkscape_edit.editingFinished.connect(self._tools_changed)
        self.template_even_edit.editingFinished.connect(self._templates_changed)
        self.template_odd_edit.editingFinished.connect(self._templates_changed)
        self.generator_edit.editingFinished.connect(self._templates_changed)
        self.inkex_path_edit.editingFinished.connect(self._templates_changed)
        form.addRow("Calendar data:", self.calendar_label)
        form.addRow("pdfjam:", self.pdfjam_edit)
        form.addRow("Inkscape:", self.inkscape_edit)
        form.addRow("Even template:", self.template_even_edit)
        form.addRow("Odd template:", self.template_odd_edit)
        form.addRow("Generator:", self.generator_edit)
        form.addRow("inkex path:", self.inkex_path_edit)
        controls.addLayout(form)

        left = QWidget()
        left_layout = QVBoxLayout(left)
        left_layout.addWidget(QLabel("Required PDF pages"))
        left_layout.addWidget(self.page_list)
        left_layout.addLayout(controls)
        splitter = QSplitter()
        splitter.addWidget(left)
        splitter.addWidget(self.preview)
        splitter.setStretchFactor(1, 1)
        self.setCentralWidget(splitter)
        self.statusBar().showMessage("Open calendar_data.csv or a project.")

    def set_calendar_data(self, path: Path) -> None:
        first, last = read_calendar_page_range(path)
        self.calendar_data = path.resolve()
        self.generated_pages.clear()
        required = self._required_pages()
        self.pages = {page: self.pages[page] for page in required if page in self.pages}
        self.calendar_label.setText(f"{path} (generated pages {first}-{last})")
        self._update_page_list()
        self._set_dirty()

    def _required_pages(self) -> list[int]:
        if not self.calendar_data:
            return []
        first, last = read_calendar_page_range(self.calendar_data)
        required = required_page_numbers(first, last)
        if self.extra_trailing_pages:
            required.extend(
                range(required[-1] + 1 if required else last + 1,
                      (required[-1] if required else last) + self.extra_trailing_pages + 1)
            )
        return required

    def _generated_pages(self) -> list[int]:
        if not self.calendar_data:
            return []
        first, last = read_calendar_page_range(self.calendar_data)
        return generated_page_numbers(first, last)

    def _all_pages(self) -> list[int]:
        if not self.calendar_data:
            return []
        return sorted(set(self._generated_pages() + self._required_pages()))

    def _update_page_list(self) -> None:
        current_page = self._current_page()
        self.page_list.clear()
        for page in self._all_pages():
            path = self.pages.get(page) or self.generated_pages.get(page)
            if page in self._generated_pages():
                text = f"Page {page:03d} - GENERATED"
                tooltip = (
                    str(path) if path
                    else "GENERATED, click on Generate preview or Generate final"
                )
            else:
                text = f"Page {page:03d} - {path.name if path else 'MISSING'}"
                tooltip = (
                    str(path) if path
                    else 'MISSING, click on "Add PDF to page" to add a page'
                )
            item = QListWidgetItem(text)
            item.setData(Qt.ItemDataRole.UserRole, page)
            item.setToolTip(tooltip)
            self.page_list.addItem(item)
        if current_page is not None:
            self._select_page(current_page)
        self._update_status()

    def _current_page(self) -> int | None:
        item = self.page_list.currentItem()
        return item.data(Qt.ItemDataRole.UserRole) if item else None

    def _select_page(self, page: int) -> None:
        for index in range(self.page_list.count()):
            if self.page_list.item(index).data(Qt.ItemDataRole.UserRole) == page:
                self.page_list.setCurrentRow(index)
                return

    def _page_changed(self, current: QListWidgetItem | None, _previous: QListWidgetItem | None) -> None:
        if not current:
            self.preview.setText("Select a page with an assigned PDF to preview it.")
            return
        page = current.data(Qt.ItemDataRole.UserRole)
        path = self.pages.get(page) or self.generated_pages.get(page)
        if not path:
            if page in self._generated_pages():
                self.preview.setText("Generate the calendar pages to preview this page.")
            else:
                self.preview.setText("This page is missing a PDF.")
            return
        self._show_pdf(path)

    def _show_pdf(self, path: Path) -> None:
        output = Path(self._temporary_directory.name) / "page.png"
        command = preview_command(self.inkscape, path, output)
        try:
            result = subprocess.run(command, capture_output=True, text=True, check=False)
        except OSError as error:
            self.preview.setText(f"Could not run Inkscape:\n{error}")
            return
        if result.returncode or not output.exists():
            self.preview.setText(f"Could not preview {path.name}:\n{result.stderr.strip()}")
            return
        pixmap = QPixmap(str(output))
        self.preview.setPixmap(pixmap.scaled(
            self.preview.size(),
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        ))

    def add_page_file(self) -> None:
        page = self._current_page()
        if page is None:
            QMessageBox.warning(self, "No page selected", "Select a required page first.")
            return
        path, _ = QFileDialog.getOpenFileName(self, "Choose PDF page", filter="PDF files (*.pdf)")
        if not path:
            return
        if Path(path).suffix.lower() != ".pdf":
            QMessageBox.warning(self, "Invalid page", "The selected file must be a PDF.")
            return
        self.pages[page] = Path(path).resolve()
        self._update_page_list()
        self._select_page(page)
        self._set_dirty()

    def add_four_pages(self) -> None:
        if not self.calendar_data:
            QMessageBox.warning(self, "No calendar data", "Open calendar_data.csv first.")
            return
        required = self._required_pages()
        last = max(required, default=0)
        self.extra_trailing_pages += 4
        self._update_page_list()
        self._set_dirty()

    def remove_four_pages(self) -> None:
        if not self.calendar_data:
            return
        required = self._required_pages()
        if self.extra_trailing_pages < 4:
            QMessageBox.warning(self, "Cannot remove pages", "There are fewer than four extra pages.")
            return
        pages = required[-4:]
        assigned = [self.pages[page] for page in pages if self.pages.get(page)]
        warning = "Remove the last four page slots?"
        if assigned:
            warning += "\nPDF files are assigned to those pages and will be removed from the project."
        answer = QMessageBox.warning(
            self,
            "Remove last 4 pages",
            warning,
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        for page in pages:
            self.pages.pop(page, None)
        self.extra_trailing_pages -= 4
        self._update_page_list()
        self._set_dirty()

    def _generate_calendar_pages(self) -> bool:
        if not self.calendar_data:
            return False
        if not self.template_even or not self.template_odd:
            QMessageBox.warning(
                self,
                "Missing templates",
                "Specify both the even and odd SVG templates first.",
            )
            return False
        templates = [
            (Path(self.template_even).expanduser().resolve(), "p%VAR_page_left%-gen.pdf"),
            (Path(self.template_odd).expanduser().resolve(), "p%VAR_page_right%-gen.pdf"),
        ]
        missing = [path for path, _pattern in templates if not path.is_file()]
        if missing:
            QMessageBox.warning(
                self,
                "Missing templates",
                "Template files not found:\n" + "\n".join(map(str, missing)),
            )
            return False
        generator = Path(self.generator).expanduser().resolve()
        if not generator.is_file():
            QMessageBox.warning(self, "Missing generator", f"Generator not found:\n{generator}")
            return False

        output_directory = Path(self._temporary_directory.name) / "generated"
        output_directory.mkdir(exist_ok=True)
        for path in output_directory.glob("p*-gen.pdf"):
            path.unlink()
        environment = os.environ.copy()
        if self.inkex_path:
            environment["PYTHONPATH"] = os.pathsep.join(
                filter(None, [self.inkex_path, environment.get("PYTHONPATH", "")])
            )
        for template, output_pattern in templates:
            command = generator_command(
                self.generator,
                template,
                self.calendar_data,
                output_pattern,
                self.extra_replacement,
                sys.executable,
            )
            try:
                result = subprocess.run(
                    command,
                    cwd=output_directory,
                    env=environment,
                    capture_output=True,
                    text=True,
                    check=False,
                )
            except OSError as error:
                QMessageBox.critical(self, "Generation failed", str(error))
                return False
            if result.returncode:
                QMessageBox.critical(
                    self,
                    "Generation failed",
                    result.stderr.strip() or result.stdout.strip() or "Inkscape generator failed",
                )
                return False

        self.generated_pages = {
            page: generated_pdf_path(output_directory, page)
            for page in self._generated_pages()
        }
        missing = [path for path in self.generated_pages.values() if not path.is_file()]
        if missing:
            QMessageBox.critical(
                self,
                "Generation failed",
                "The generator did not create:\n" + "\n".join(map(str, missing)),
            )
            self.generated_pages.clear()
            return False
        self._update_page_list()
        return True

    def _ordered_page_paths(self) -> list[Path] | None:
        paths = []
        for page in self._all_pages():
            path = self.pages.get(page) or self.generated_pages.get(page)
            if not path or not path.is_file():
                return None
            paths.append(path)
        return paths

    def _generate(self, booklet: bool) -> None:
        self._tools_changed()
        self._templates_changed()
        if not self.calendar_data:
            QMessageBox.warning(self, "No calendar data", "Open calendar_data.csv first.")
            return
        missing = [
            page for page in self._required_pages()
            if not self.pages.get(page) or not self.pages[page].is_file()
        ]
        if missing:
            QMessageBox.warning(self, "Missing pages", "Assign PDFs for: " + ", ".join(map(str, missing)))
            return
        if not self._generate_calendar_pages():
            return
        page_paths = self._ordered_page_paths()
        if not page_paths:
            QMessageBox.critical(self, "Generation failed", "No complete page list is available.")
            return
        output, _ = QFileDialog.getSaveFileName(
            self,
            "Save generated PDF",
            "calendar.pdf" if booklet else "calendar-single-page.pdf",
            "PDF files (*.pdf)",
        )
        if not output:
            return
        command = [self.pdfjam, "--vanilla", "--rotateoversize", "false", "--quiet"]
        if booklet:
            command += ["--booklet", "true", "--landscape"]
        command += ["--outfile", output] + [str(path) for path in page_paths]
        try:
            result = subprocess.run(command, capture_output=True, text=True, check=False)
        except OSError as error:
            QMessageBox.critical(self, "Generation failed", str(error))
            return
        if result.returncode:
            error = result.stderr.strip() or "pdfjam failed"
            if "pdfpages.sty is not installed" in error:
                error += (
                    "\n\nThe active TeX environment does not contain pdfpages.sty. "
                    "Check with: kpsewhich pdfpages.sty"
                )
            QMessageBox.critical(self, "Generation failed", error)
            return
        self.statusBar().showMessage(f"Generated {output}")

    def generate_preview(self) -> None:
        self._generate(False)

    def generate_final(self) -> None:
        self._generate(True)

    def choose_calendar_data(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Open calendar data", filter="CSV files (*.csv)")
        if path:
            try:
                self.set_calendar_data(Path(path))
            except ValueError as error:
                QMessageBox.critical(self, "Invalid calendar data", str(error))

    def save_project_as(self) -> None:
        path, _ = QFileDialog.getSaveFileName(self, "Save project", "calendar-pdf.json", "JSON files (*.json)")
        if path:
            self.project_path = Path(path)
            self.save_project()

    def save_project(self) -> None:
        self._tools_changed()
        self._templates_changed()
        if not self.project_path or not self.calendar_data:
            return self.save_project_as()
        write_project(
            self.project_path,
            project_data(
                self.calendar_data,
                self.pages,
                self.pdfjam,
                self.inkscape,
                self.extra_trailing_pages,
                self.template_even,
                self.template_odd,
                self.generator,
                self.inkex_path,
                self.extra_replacement,
            ),
        )
        self.setWindowModified(False)
        self.statusBar().showMessage(f"Saved {self.project_path}")

    def choose_project(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Load project", filter="JSON files (*.json)")
        if path:
            self.load_project(Path(path))

    def load_project(self, path: Path) -> None:
        try:
            data = read_project(path)
            calendar_data = Path(data["calendar_data"])
            if not calendar_data.is_absolute():
                calendar_data = (path.parent / calendar_data).resolve()
            def resolve_path(value: str) -> Path:
                path_value = Path(value).expanduser()
                return path_value if path_value.is_absolute() else (path.parent / path_value).resolve()

            pages = {
                int(page): resolve_path(value)
                for page, value in data["pages"].items()
                if value
            }
            self.pdfjam = data.get("pdfjam", DEFAULT_PDFJAM)
            self.inkscape = data.get("inkscape", DEFAULT_INKSCAPE)
            self.template_even = data.get("template_even", "")
            self.template_odd = data.get("template_odd", "")
            self.generator = data.get("generator", DEFAULT_GENERATOR)
            self.inkex_path = data.get("inkex_path", DEFAULT_INKEX_PATH)
            self.extra_replacement = data.get("extra_replacement", "")
            if not self.template_even:
                candidate = path.parent / "template-even-fr.svg"
                if candidate.is_file():
                    self.template_even = str(candidate)
            if not self.template_odd:
                candidate = path.parent / "template-odd-fr.svg"
                if candidate.is_file():
                    self.template_odd = str(candidate)
            self.template_even = str(resolve_path(self.template_even)) if self.template_even else ""
            self.template_odd = str(resolve_path(self.template_odd)) if self.template_odd else ""
            self.generator = str(resolve_path(self.generator))
            self.project_path = path.resolve()
            self.pages = pages
            self.extra_trailing_pages = int(data.get("extra_trailing_pages", 0))
            self.set_calendar_data(calendar_data)
            self.pdfjam_edit.setText(self.pdfjam)
            self.inkscape_edit.setText(self.inkscape)
            self.template_even_edit.setText(self.template_even)
            self.template_odd_edit.setText(self.template_odd)
            self.generator_edit.setText(self.generator)
            self.inkex_path_edit.setText(self.inkex_path)
            self.statusBar().showMessage(f"Loaded {path}")
            self.setWindowModified(False)
        except (KeyError, OSError, TypeError, ValueError, json.JSONDecodeError) as error:
            QMessageBox.critical(self, "Could not load project", str(error))

    def _update_status(self) -> None:
        required = self._required_pages()
        missing = sum(
            not self.pages.get(page) or not self.pages[page].is_file()
            for page in required
        )
        self.statusBar().showMessage(f"{len(required) - missing}/{len(required)} required pages assigned")

    def _tools_changed(self) -> None:
        self.pdfjam = self.pdfjam_edit.text().strip() or DEFAULT_PDFJAM
        self.inkscape = self.inkscape_edit.text().strip() or DEFAULT_INKSCAPE
        self._set_dirty()

    def _templates_changed(self) -> None:
        self.template_even = self.template_even_edit.text().strip()
        self.template_odd = self.template_odd_edit.text().strip()
        self.generator = self.generator_edit.text().strip() or DEFAULT_GENERATOR
        self.inkex_path = self.inkex_path_edit.text().strip() or DEFAULT_INKEX_PATH
        self._set_dirty()

    def _set_dirty(self) -> None:
        self.setWindowModified(True)

    def closeEvent(self, event: QCloseEvent) -> None:
        if not self.isWindowModified():
            event.accept()
            return
        answer = QMessageBox.warning(
            self,
            "Unsaved project",
            "Save changes before closing?",
            QMessageBox.StandardButton.Save
            | QMessageBox.StandardButton.Discard
            | QMessageBox.StandardButton.Cancel,
        )
        if answer == QMessageBox.StandardButton.Save:
            self.save_project()
            event.accept()
        elif answer == QMessageBox.StandardButton.Discard:
            event.accept()
        else:
            event.ignore()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--calendar-data", type=Path)
    parser.add_argument("--project", type=Path)
    parser.add_argument("--pdfjam", default=DEFAULT_PDFJAM)
    parser.add_argument("--inkscape", default=DEFAULT_INKSCAPE)
    args = parser.parse_args(argv)
    app = QApplication(sys.argv)
    window = PdfBuilder(args.calendar_data, args.project)
    window.pdfjam = args.pdfjam if not args.project else window.pdfjam
    window.inkscape = args.inkscape if not args.project else window.inkscape
    window.pdfjam_edit.setText(window.pdfjam)
    window.inkscape_edit.setText(window.inkscape)
    window._update_status()
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
