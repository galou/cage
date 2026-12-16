==================
Calendar generator
==================

This project generates a weekly photo calendar (or another book) from SVG
templates and CSV data.  The normal output is an A4 landscape PDF imposed as a
booklet: print it duplex, cut each sheet down the middle, and bind the A5
pages.

The repository contains the reusable calendar engine.  A real calendar project
keeps its private photos, data files, and manually designed pages beside a
small ``CMakeLists.txt`` that points back to this repository's ``cmake``
directory and templates.

Requirements
------------

- CMake
- Python 3
- Inkscape with the ``inkscape_generator``_ extension
- ``pdfjam`` (from TeX Live) and its PDF utilities

.. _`inkscape_generator`: https://github.com/galou/inkscape_generator

The image cropper and PDF generator additionally require Pillow, NumPy, and PyQt6.  The included
``pixi.toml`` installs these Python packages.

The PDF page builder is a PyQt6 application and uses the configured
``pdfjam`` and ``inkscape`` executables.  Both default to those names on
``PATH``.

How the calendar is generated
-----------------------------

The pipeline has four independent inputs:

1. ``generate_csv.py`` combines the year, birthdays, holidays, moon phases,
   namedays, and month translations into one row per week.
2. Each row contains a ``code`` such as ``2024-01`` and the page numbers used
   by the SVG generator.
3. The photo for a code is named ``week-CODE.jpg`` and is referenced by the
   image element in ``template-odd-fr.svg``.  The current templates expect
   landscape photos with a 3:2 ratio (15:10).
4. CMake runs the Inkscape generator for the weekly pages and ``pdfjam`` first
   creates a single-page PDF and then imposes the pages as an A4 booklet.

The image path in the SVG template is project-specific.  Copy or symlink the
templates into the calendar project and change the ``file:///.../week-%VAR_code%.jpg``
reference in both language-specific templates to that project's ``images``
directory.

The generated PDF may contain manual pages before and after the generated
weekly pages.  The total page count must be a multiple of four for booklet
imposition.

Preparing pictures
------------------

The laborious part of the workflow is assigning and cropping photographs.  A
small Tk/Pillow application is included for this step:

.. code-block:: console

   python3 crop_calendar_images.py SOURCE_DIR \
       --output images --calendar-data calendar_data.csv

It provides three panes:

- **Available pictures** lists images recursively from ``SOURCE_DIR``.  More
  folders or individual files can be added after startup.  A check icon marks
  included pictures; a warning icon marks pictures with an edited crop that
  have not yet been included.
- **Chosen pictures** assigns them, in order, to the week codes from
  ``calendar_data.csv`` and allows reordering.
- **Crop preview** shows the selected input image.  Use the mouse wheel to
  zoom, drag one of the four corners to resize the crop while preserving the
  configured ratio, and right-drag inside the crop to move it.

``Save pictures`` writes ``week-YYYY-WW.jpg`` files to ``OUTPUT_DIR``.  The cropper
does not modify originals.  ``Save project`` stores input folders, added files,
the output folder, selected image paths, ordering, and crop rectangles in a
JSON project file.  ``Load project`` restores that state and automatically
adds the directories containing its referenced images, so a project can be
opened directly without passing source directories.  For example:

.. code-block:: console

   python3 crop_calendar_images.py --project calendar-images.json

Without
``--calendar-data``, use ``--year`` to create 52 sequential weekly slots.
When ``--project`` is used, its saved crop ratio is loaded before any image
analysis and takes precedence over the input images.

The crop ratio can be supplied explicitly, for example
``--ratio 3:2``.  If omitted, the application analyzes the input image
dimensions, suggests the most common aspect ratio, and allows it to be
overridden before editing.  The active ratio is shown in the toolbar and can
also be changed there.

Exported images are resized to the project ``export_width_pixels`` setting
(1456 pixels by default); their height is derived from the active crop ratio.
Use ``--export-width`` at startup or the **Export width** control in the
toolbar to change it.

Work files store the active ratio and whether each crop is custom.  When a
work file uses another ratio, projects without custom crops are updated
automatically.  Projects with custom crops ask whether those crops should be
reset; declining leaves the current session unchanged.

Keyboard shortcuts
------------------

- ``Enter``: add the selected input image
- ``Delete``: remove the selected chosen image
- ``Ctrl+Up`` / ``Ctrl+Down``: reorder the chosen image
- ``Ctrl+S``: save project; ``Ctrl+Shift+S``: save pictures
- ``Ctrl+O``: load work
- ``+`` / ``-`` / ``0``: zoom in, zoom out, or fit the image
- ``R``: reset the current crop to the default region

When closing the application with unsaved crop-region changes, a dialog lets
you save the work file, discard the changes, or cancel closing.

Data files
----------

Create ``birthdays.csv`` with one ``YYYY-MM-DD,name`` entry per line.
Unknown birth years may use ``0000`` or ``0001``; birthdays on 29 February are
not supported.

Create event-like files with one ``YYYY-MM-DD,name`` entry per line:

- ``holidays.csv`` for holidays (the year is the calendar year);
- ``moon.csv`` for moon phases;
- an optional event file passed with ``--event-file``.

``holidays.csv`` can be generated with ``generate_holidays_fr.py`` or
``generate_holidays_cz.py``.  ``moon.csv`` through 2031 is included in
``templates``.  Month translations contain one translated month name per
line; the repository includes French and Czech examples.

Example workflow
----------------

From a private calendar directory containing the inputs and copied templates:

.. code-block:: console

   python3 /path/to/cage/generate_csv.py \
       -s 8 \
       -b birthdays.csv \
       -d holidays.csv \
       -m moon.csv \
       -t months-fr.csv \
       2024 > calendar_data.csv

   python3 /path/to/cage/crop_calendar_images.py \
       raw/parents images --calendar-data calendar_data.csv

   mkdir -p build
   cmake -S . -B build
   cmake --build build --target calendar.pdf-booklet

For quick inspection before imposition, build ``calendar.pdf-single_page``.
The exact template and manually-created page list are configured in the
project's ``CMakeLists.txt``.

PDF page builder
----------------

For users who do not want to edit CMake, ``calendar_pdf_builder.py`` provides
a graphical way to add the manual PDF pages around the pages described by
``calendar_data.csv``.  It keeps the existing CMake workflow available; the
builder is an alternative, not a replacement.

Start it with:

.. code-block:: console

   python3 /path/to/cage/calendar_pdf_builder.py \
       --calendar-data calendar_data.csv

The application lists the required manual A5 pages before the first generated
page and after the last one.  The trailing page count is rounded up so the
complete calendar has a multiple of four A5 pages.  Select a page, choose
**Add PDF to page**, and the assigned PDF is previewed with Inkscape.
**Add 4 pages** extends the end of the calendar; **Remove last 4 pages**
removes those slots after a warning, including a warning when assigned files
would be removed.  Generation is refused while any required page is missing.

**Generate preview** creates the single-page PDF.  **Generate final** creates
the landscape booklet PDF.  **Save project** stores the CSV path, page
assignments, odd/even SVG templates, the Inkscape generator path, and
executable paths in JSON.  The generated calendar pages between the manual
pages are regenerated from both templates before either PDF is assembled.  A
project can be reopened with:

.. code-block:: console

   python3 /path/to/cage/calendar_pdf_builder.py --project calendar-pdf.json

The executable paths can be overridden with ``--pdfjam`` and ``--inkscape``.

``pdfjam`` needs the LaTeX ``pdfpages`` package.  When using the Pixi
environment, make sure the system ``pdfjam`` and TeX executables are visible
(``texlive-core`` is intentionally not installed by Pixi, because its
minimal conda package does not include ``pdfpages.sty``).

.. code-block:: console

   command -v pdfjam
   kpsewhich pdfpages.sty

On Debian/Ubuntu, install the distribution package that provides
``pdfpages.sty`` if the second command prints nothing.  An operating-system
TeX package can be hidden when Pixi's incomplete TeX environment takes
precedence on ``PATH``.

Managing images with links
--------------------------

The original workflow can keep large source pictures outside the calendar
directory and create relative symbolic links in ``images``.  A two-column
space-separated file maps each source path to its generated name:

.. code-block:: console

   gawk --file create_links.awk < images/links.csv

This is useful when the same source archive is shared by several calendars.
The cropper instead writes independent JPEG outputs, which is simpler for a
first application and makes its result portable.

Printing
--------

Print the booklet PDF on A4, landscape, duplex, with long-edge binding and
colour enabled.  Make a test print first: printer scaling must be disabled
(``100%`` or ``actual size``) when physical dimensions matter.

Troubleshooting
---------------

- Check that every ``week-CODE.jpg`` exists and is readable by Inkscape.
- Check that all pictures use the same landscape ratio; ImageMagick can list
  dimensions with ``identify *.jpg``.
- Build the ``-single_page`` target to distinguish template/data problems from
  booklet imposition problems.
- If adding manual pages, ensure the final page count remains divisible by
  four.

Further research
----------------

The comparison of existing open-source calendar, photo-layout, cropping, and
booklet-imposition tools is recorded in
``docs/research/photo-calendar-tools.md``.
