"""Create, annotate and render native PowerPoint deliveries."""
import argparse
import json
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
from zipfile import ZipFile


def outline(path):
    slides = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(slides, list) or not slides:
        raise ValueError("Expected a nonempty array of slides")
    for index, slide in enumerate(slides, 1):
        if (not isinstance(slide, dict) or not isinstance(slide.get("title"), str)
                or not slide["title"].strip() or not isinstance(slide.get("notes"), str)
                or not isinstance(slide.get("bullets"), list)
                or not all(isinstance(text, str) for text in slide["bullets"])):
            raise ValueError(f"Slide {index} needs a title, string bullets and notes")
    return slides


def speaker_notes(slide):
    if not slide.has_notes_slide:
        return ""
    frame = slide.notes_slide.notes_text_frame
    return frame.text if frame is not None else ""


def create(args, temp):
    from pptx import Presentation
    source = outline(args.outline)
    deck = Presentation()
    for item in source:
        slide = deck.slides.add_slide(deck.slide_layouts[1])
        slide.shapes.title.text = item["title"]
        slide.placeholders[1].text = "\n".join(item["bullets"])
        slide.notes_slide.notes_text_frame.text = item["notes"]
    deck.save(temp)
    delivered = Presentation(temp)
    actual = [(s.shapes.title.text, s.placeholders[1].text, speaker_notes(s)) for s in delivered.slides]
    expected = [(s["title"], "\n".join(s["bullets"]), s["notes"]) for s in source]
    if actual != expected:
        raise ValueError("Saved slide content differs from the outline")


def notes(args, temp):
    from pptx import Presentation
    deck = Presentation(args.input)
    if not 1 <= args.slide <= len(deck.slides):
        raise ValueError(f"Slide must be between 1 and {len(deck.slides)}")
    original_notes = [speaker_notes(s) for s in deck.slides]
    slide = deck.slides[args.slide - 1]
    had_notes = slide.has_notes_slide
    part = slide.notes_slide.part
    frame = slide.notes_slide.notes_text_frame
    if frame is None:
        raise ValueError("The slide notes master has no editable notes body")
    text = args.text.read_text(encoding="utf-8").rstrip("\r\n")
    frame.text = text
    if had_notes:
        target = str(part.partname).lstrip("/")
        with ZipFile(args.input) as original, ZipFile(temp, "w") as saved:
            saved.comment = original.comment
            for entry in original.infolist():
                saved.writestr(entry, part.blob if entry.filename == target else original.read(entry))
    else:
        deck.save(temp)
    original_notes[args.slide - 1] = text
    reopened = Presentation(temp)
    if [speaker_notes(s) for s in reopened.slides] != original_notes:
        raise ValueError("The saved notes do not match the requested change")


def render(args):
    from PIL import Image, ImageDraw, ImageOps
    from pptx import Presentation
    dest = args.output.resolve()
    if dest.exists():
        raise FileExistsError(f"Choose a fresh review directory: {dest}")
    source = args.input.resolve(strict=True)
    expected = len(Presentation(source).slides)
    if not expected:
        raise ValueError("Presentation contains no slides")
    dest.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=dest.parent) as scratch:
        work = Path(scratch)
        results = work / "review"
        results.mkdir()
        subprocess.run(["soffice", "-env:UserInstallation=" + (work / "profile").as_uri(),
                        "--headless", "--convert-to", "pdf", "--outdir", str(results), str(source)], check=True)
        pdf = results / (source.stem + ".pdf")
        subprocess.run(["pdftoppm", "-r", "110", "-png", str(pdf), str(results / "slide")], check=True)
        pages = sorted(results.glob("slide-*.png"), key=lambda p: int(p.stem.rsplit("-", 1)[1]))
        if len(pages) != expected:
            raise ValueError(f"Rendered {len(pages)} pages for {expected} slides")
        columns = min(4, expected)
        sheet = Image.new("RGB", (columns * 320, ((expected + columns - 1) // columns) * 210), "white")
        draw = ImageDraw.Draw(sheet)
        for i, page in enumerate(pages):
            x, y = (i % columns) * 320, (i // columns) * 210
            with Image.open(page) as image:
                preview = ImageOps.contain(image.convert("RGB"), (308, 180))
                sheet.paste(preview, (x + (320 - preview.width) // 2, y + 3))
            draw.text((x + 6, y + 185), f"Slide {i + 1}", fill="black")
        sheet.save(results / "contact-sheet.png")
        results.rename(dest)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    build = commands.add_parser("create")
    build.add_argument("outline", type=Path)
    update = commands.add_parser("notes")
    update.add_argument("input", type=Path)
    update.add_argument("slide", type=int)
    update.add_argument("text", type=Path)
    preview = commands.add_parser("render")
    preview.add_argument("input", type=Path)
    for command in (build, update, preview):
        command.add_argument("output", type=Path)
    args = parser.parse_args()
    if args.action == "render":
        render(args)
        return
    dest = args.output.resolve()
    if dest.suffix.lower() != ".pptx":
        parser.error("A .pptx output path is required")
    if dest.exists():
        parser.error(f"Choose a new output path: {dest}")
    dest.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=dest.parent) as scratch:
        temp = Path(scratch) / "delivery.pptx"
        (create if args.action == "create" else notes)(args, temp)
        os.link(temp, dest)  # Publish after verification; never overwrite an existing file.


if __name__ == "__main__":
    main()
