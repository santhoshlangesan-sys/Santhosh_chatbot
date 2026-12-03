"""Extract a large PDF into a page-organized Markdown text file.

Run from the repository root:
    uv run python Backend/RAG_Project/pdf_Retrieval.py

By default, this reads the scorecards PDF from the user's Downloads folder and
writes extracted text to Backend/RAG_Project/data. The PDF is processed one
page at a time to keep memory usage low. This extracts selectable PDF text; it
does not run OCR on scanned pages.
"""

import argparse
import os
import tempfile
from pathlib import Path

from pypdf import PdfReader


DEFAULT_PDF_PATH = (
    Path.home()
    / "Downloads"
    / "Mens_International_Cricket_All_Available_Scorecards.pdf"
)
DEFAULT_MARKDOWN_PATH = (
    Path(__file__).parent
    / "data"
    / "Mens_International_Cricket_All_Available_Scorecards.md"
)


class PDFRetrieval:
    """Extract PDF page text and save it as Markdown."""

    def __init__(
        self,
        pdf_path: Path = DEFAULT_PDF_PATH,
        markdown_path: Path = DEFAULT_MARKDOWN_PATH,
    ) -> None:
        self.pdf_path = Path(pdf_path).expanduser().resolve()
        self.markdown_path = Path(markdown_path).expanduser().resolve()

    def extract_to_markdown(self, overwrite: bool = False) -> int:
        """Extract every page and return the number of pages processed."""
        if not self.pdf_path.is_file():
            raise FileNotFoundError(f"PDF file not found: {self.pdf_path}")
        if self.markdown_path.exists() and not overwrite:
            raise FileExistsError(
                f"{self.markdown_path} already exists. "
                "Choose another path or pass --overwrite."
            )

        self.markdown_path.parent.mkdir(parents=True, exist_ok=True)
        reader = PdfReader(self.pdf_path, strict=False)
        if reader.is_encrypted:
            raise ValueError(f"Encrypted PDFs are not supported: {self.pdf_path}")

        page_count = len(reader.pages)
        temporary_path: Path | None = None
        pages_with_text = 0

        try:
            with tempfile.NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                dir=self.markdown_path.parent,
                prefix=f".{self.markdown_path.name}.",
                suffix=".partial",
                delete=False,
            ) as output_file:
                temporary_path = Path(output_file.name)
                output_file.write(f"# {self.pdf_path.stem}\n\n")
                output_file.write(
                    f"Source PDF: `{self.pdf_path.name}`  \n"
                    f"Pages: {page_count}\n\n"
                )

                for page_number, page in enumerate(reader.pages, start=1):
                    page_text = page.extract_text() or ""
                    if page_text.strip():
                        pages_with_text += 1

                    output_file.write(f"## Page {page_number}\n\n")
                    output_file.write(page_text.strip() or "_No extractable text._")
                    output_file.write("\n\n")

                    if page_number % 250 == 0 or page_number == page_count:
                        print(
                            f"Processed {page_number:,}/{page_count:,} pages "
                            f"({pages_with_text:,} with text)..."
                        )

            os.replace(temporary_path, self.markdown_path)
            temporary_path = None
            print(f"Markdown saved to: {self.markdown_path}")
            print(f"Pages containing extractable text: {pages_with_text:,}")
            return page_count
        finally:
            if temporary_path is not None:
                temporary_path.unlink(missing_ok=True)


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Extract the scorecards PDF to a Markdown file."
    )
    parser.add_argument(
        "--pdf",
        type=Path,
        default=DEFAULT_PDF_PATH,
        help=f"Source PDF path (default: {DEFAULT_PDF_PATH}).",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=DEFAULT_MARKDOWN_PATH,
        help=f"Output Markdown path (default: {DEFAULT_MARKDOWN_PATH}).",
    )
    parser.add_argument(
        "--overwrite",
        action="store_true",
        help="Replace the output file if it already exists.",
    )
    args = parser.parse_args()

    extractor = PDFRetrieval(pdf_path=args.pdf, markdown_path=args.output)
    pages_processed = extractor.extract_to_markdown(overwrite=args.overwrite)
    print(f"Finished extracting {pages_processed:,} pages.")


if __name__ == "__main__":
    main()
