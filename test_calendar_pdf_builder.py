from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from calendar_pdf_builder import (
    DEFAULT_INKSCAPE,
    DEFAULT_PDFJAM,
    generated_page_numbers,
    generated_pdf_path,
    generator_command,
    project_data,
    preview_command,
    read_calendar_page_range,
    required_page_numbers,
)


class CalendarPdfBuilderTests(unittest.TestCase):
    def test_reads_page_range_from_calendar_data(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "calendar_data.csv"
            path.write_text("code,page_left,page_right\nx,8,9\ny,10,11\n", encoding="utf-8")
            self.assertEqual(read_calendar_page_range(path), (8, 11))

    def test_required_pages_are_before_and_after_and_multiple_of_four(self):
        self.assertEqual(required_page_numbers(8, 117), [1, 2, 3, 4, 5, 6, 7, 118, 119, 120])
        self.assertEqual(max(required_page_numbers(8, 117)), 120)

    def test_generated_pages_cover_calendar_data_range(self):
        self.assertEqual(generated_page_numbers(8, 129), list(range(8, 130)))

    def test_generator_command_uses_page_output_pattern(self):
        command = generator_command("generator.py", Path("template.svg"), Path("calendar_data.csv"), "p%VAR_page_left%-gen.pdf")
        self.assertIn("--output-pattern=p%VAR_page_left%-gen.pdf", command)
        self.assertEqual(command[-1], "template.svg")

    def test_generated_pdf_path_supports_unpadded_generator_output(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "p8-gen.pdf"
            path.touch()
            self.assertEqual(generated_pdf_path(Path(directory), 8), path)

    def test_project_uses_configured_tools(self):
        data = project_data(Path("calendar_data.csv"), {1: Path("cover.pdf")}, DEFAULT_PDFJAM, DEFAULT_INKSCAPE)
        self.assertEqual(data["pdfjam"], "pdfjam")
        self.assertEqual(data["pages"]["1"], "cover.pdf")

    def test_project_persists_extra_trailing_pages(self):
        data = project_data(Path("calendar_data.csv"), {}, DEFAULT_PDFJAM, DEFAULT_INKSCAPE, 4)
        self.assertEqual(data["extra_trailing_pages"], 4)

    def test_preview_command_uses_supported_inkscape_options(self):
        command = preview_command("inkscape", Path("page.pdf"), Path("page.png"))
        self.assertNotIn("--pdf-page=1", command)
        self.assertIn("--export-type=png", command)
        self.assertIn("--export-background=white", command)
        self.assertIn("--export-background-opacity=1", command)

