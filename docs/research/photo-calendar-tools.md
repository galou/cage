# Open-source tools relevant to Cage

This note compares existing projects and libraries that are relevant to
turning a set of photographs into Cage's weekly calendar images and booklet
PDF. Sources are project repositories or official manuals.

## What Cage already provides

Cage's current contract is a CSV row per week, an image named
`week-YYYY-WW.jpg`, and SVG templates that embed that image. The CMake module
uses `pdfjam` for both the single-page PDF and booklet imposition:

- [`README.rst`](../../README.rst)
- [`cmake/calendar.cmake`](../../cmake/calendar.cmake#L249-L263)
- [`csvcalendar.py`](../../csvcalendar.py#L333-L341), where the week code is
  derived from the Monday date

The image-preparation application should therefore produce Cage's existing
names rather than independently recalculating ISO week years. This matters at
year boundaries, where the calendar year associated with a Monday and the ISO
week year can differ.

## Photo selection and composition

[Photo Composition Designer](https://github.com/pamagister/Photo-Composition-Designer)
stores project data separately from the original photos, including assignment,
zoom, and focal-point information
([project/models.py](https://github.com/pamagister/Photo-Composition-Designer/blob/main/src/photo_composition_designer/project/models.py#L115-L142)).
Its distribution module separates proposing a composition from applying it
([project/distribution.py](https://github.com/pamagister/Photo-Composition-Designer/blob/main/src/photo_composition_designer/project/distribution.py#L1-L18)).

It is a useful design reference for a future non-destructive crop manifest,
but it is not a verified drop-in producer of Cage's `week-YYYY-WW.jpg` files.
For the first milestone, direct JPEG export is simpler; a manifest can be
added later without changing the generated filenames.

[PhotoCalendar](https://github.com/stranskyjan/photo-calendar) documents a
week-oriented photo calendar and sorts its input filenames in its source
([photocalendar.py](https://github.com/stranskyjan/photo-calendar/blob/master/photocalendar/photocalendar.py#L313-L319)).
Alphabetical ordering is convenient for batch tools but is unsafe as the
primary contract for Cage: explicit week-to-source assignment avoids silently
putting a photograph in the wrong week.

## Cropping and image handling

[Pillow](https://github.com/python-pillow/Pillow) is a suitable building
block for the cropper. `ImageOps.fit` implements aspect-ratio cropping with
configurable centering
([ImageOps.py](https://github.com/python-pillow/Pillow/blob/main/src/PIL/ImageOps.py#L591-L620)).
The application should keep originals untouched and export derived images.

[calgen](https://github.com/krkakrka/calgen) is a useful reference for
production image handling: its image module addresses EXIF orientation, ICC
conversion, and effective DPI
([images.py](https://github.com/krkakrka/calgen/blob/main/src/calgen/images.py#L16-L67)).
The Cage cropper currently handles EXIF orientation and should eventually add
low-resolution/effective-DPI warnings before printing.

Recommended validation cases are EXIF-rotated images, portrait images,
non-ASCII filenames, missing or duplicate week mappings, and source images
whose resolution is too low for the print slot.

## Booklet imposition

The repository already uses
[`pdfjam`](https://github.com/rrthomas/pdfjam), so it should remain the
baseline while the calendar workflow is simplified. [pdfbook2](https://github.com/jenom/pdfbook2)
is an alternative, but its manual says content is cropped by default and that
`--no-crop` disables that behavior
([manual](https://github.com/jenom/pdfbook2/blob/master/pdfbook2/pdfbook2.1#L9-L12),
[option](https://github.com/jenom/pdfbook2/blob/master/pdfbook2/pdfbook2.1#L74-L77)).
Its documentation also describes a default signature of four, while the
implementation has a default of zero
([manual](https://github.com/jenom/pdfbook2/blob/master/pdfbook2/pdfbook2.1#L93-L96),
[implementation](https://github.com/jenom/pdfbook2/blob/master/pdfbook2/pdfbook2#L278-L285)).
Any evaluation should specify signature and crop options explicitly and use a
folded duplex proof.

## Recommendation

Keep the SVG/CSV/CMake/pdfjam pipeline and make image preparation the first
focused application. The current three-pane cropper follows that boundary:
it assigns source images in explicit order from `calendar_data.csv`, enforces
the project's 3:2 landscape crop, and writes the established
`week-YYYY-WW.jpg` names. The next robust increment should persist a crop
manifest and report missing, duplicate, and low-resolution assignments before
export.

## PDF page-builder implementation references

The page-builder application keeps `pdfjam` as the booklet-imposition tool.
Its upstream documentation lists the booklet and page-layout options used by
the existing CMake pipeline:
[pdfjam options](https://github.com/pdfjam/pdfjam#comprehensive-list-of-options).

For applications that need to create blank PDF pages rather than merely
assemble existing files, `pypdf` exposes `PdfWriter.add_blank_page` in its
official API:
[PdfWriter API](https://pypdf.readthedocs.io/en/stable/modules/PdfWriter.html).
The current builder intentionally does not create blank pages, because every
manual slot must be assigned a concrete A5 PDF by the user.

Inkscape documents PDF import/export and page-selection options in its
upstream command-line manual:
[Inkscape command-line manual](https://inkscape.org/doc/inkscape-man.html).
The builder uses the configured Inkscape executable to render the selected
PDF page for the Qt preview.
