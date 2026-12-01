---
name: presentation-handoff
description: Deliver editable PowerPoint presentations (.pptx files) from approved outlines, update presenter notes in existing decks, and inspect rendered slide images for layout problems.
---
# Presentation handoff

Work from the approved content or the original deck. Keep an untouched copy of the input. Commands below assume the skill directory as the working directory; pass input and destination paths from the actual project. Use Python with `python-pptx` and Pillow. Rendering also uses `soffice` (LibreOffice) and `pdftoppm` (Poppler) on PATH.

## Create an editable deck with presenter notes

Applies when: Create or prepare a native slide deck with speaker notes for a research readout, project briefing, or presentation from approved material.
Inputs: The ordered slide titles, findings, supporting evidence and presenter notes.
Output: An editable PowerPoint file with native title and body placeholders and notes for each slide.

1. Choose one finding per slide. Put the conclusion in the title and its evidence in the body. Put the explanation, source and caveats in the speaker notes.
2. Write a JSON array in slide order. Each object has a nonempty `title`, a `bullets` array of strings and a `notes` string.
3. Run the included script. It creates editable text shapes and stores notes through `slide.notes_slide.notes_text_frame`. Reopen the saved deck and check titles, body text and notes against the outline.

```json
[{"title":"Customers lose the booking link","bullets":["Four of six participants searched their inbox twice."],"notes":"Explain how the interviews were sampled. One participant kept the link in their calendar."}]
```

```sh
python scripts/deck.py create outline.json readout.pptx
```

## Revise the notes of one existing slide

Applies when: Update the speaker notes or presenter script in an existing PowerPoint deck while keeping the slide content editable.
Inputs: The source presentation, one-based slide number in presentation order, and a UTF-8 notes file.
Output: A separate native deck with the intended slide’s notes changed.

1. Confirm the slide title and position in the source deck. Identify the slide in its presentation order. Resolve the slide's notes relationship to the correct `ppt/notesSlides/notesSlide*.xml` part. The part's number need not equal the slide number.
2. Replace only the notes body. The helper uses `slide.notes_slide.notes_text_frame` to locate the notes placeholder and leaves the slide-image and number placeholders in place. When the notes part exists, all other package members retain their original bytes. When it is missing, the presentation library creates the native notes relationship and part.
3. The helper reopens the result to compare the notes from every slide. Check the visual appearance of the saved file in its intended application before handoff.

```sh
python scripts/deck.py notes original.pptx 2 revised-notes.txt for-delivery.pptx
```

## Render a contact sheet and inspect slide layout

Applies when: Render PowerPoint slides as thumbnails, review a contact sheet, or inspect the presentation for overlapping text, clipping and collisions.
Inputs: The finished editable slide deck and the fonts used by its audience.
Output: A PDF render, a numbered thumbnail grid and individual slide images for a visual layout check.

1. Render the actual PPTX to PDF with LibreOffice, then convert its pages to images. The helper checks that the render produced exactly one image per slide and assembles them into `contact-sheet.png`.
2. Inspect each thumbnail for missing content, unexpectedly different alignment, or title/body collisions. Open the full-size PNG of each suspect slide and check the actual text edges and shape ordering. Record slide numbers and specific affected elements.
3. Correct confirmed overlap or clipping in the editable slide deck. Render to a fresh directory and inspect the corrected slides again. A successful render verifies file conversion; a visual observation is needed to report a clean layout.

```sh
python scripts/deck.py render for-delivery.pptx review-01
```

The native slide and notes APIs are documented by [python-pptx](https://python-pptx.readthedocs.io/en/latest/api/slides.html). For render options, see [LibreOffice conversion filters](https://help.libreoffice.org/latest/en-US/text/shared/guide/convertfilters.html).
