"""Document loading for the LlamaIndex RAG pipeline.

Parser-backed files (PDF / Office / e-book) are converted through the shared
document-parse bridge (``deeptutor/services/parsing``), whose built-in
``text_only`` engine owns extraction (PyMuPDF for PDFs, plain text otherwise).
Images a parser extracts into its asset directory are indexed as text through
the visual-asset documents built from their captions.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
import logging
from pathlib import Path
from typing import Any, Iterable

from llama_index.core import Document

from deeptutor.services.rag.source_pages import SourcePageError
from deeptutor.services.rag.visual_assets import VisualAssetCandidate, collect_visual_assets
from deeptutor.utils.file_types import FileTypeRouter


@dataclass(frozen=True)
class _ImageSource:
    """An image the parser extracted, plus the document it came from.

    ``path`` is the image file on disk.
    ``origin`` is the document it belongs to: the image itself for a standalone
    image file, or the source PDF/e-book for an image extracted during parsing —
    so retrieval cites the source document rather than an opaque cache asset.
    """

    path: Path
    origin: Path
    visual: VisualAssetCandidate | None = None


class LlamaIndexDocumentLoader:
    """Convert source files into LlamaIndex ``Document`` objects."""

    def __init__(self, logger=None) -> None:
        self.logger = logger or logging.getLogger(__name__)
        self._pdf_documents: dict[str, list[Any]] = {}

    async def load(
        self,
        file_paths: Iterable[str],
        *,
        kb_dir: Path | None = None,
        visual_candidates: list[VisualAssetCandidate] | None = None,
    ) -> list[Any]:
        documents: list[Any] = []
        classification = FileTypeRouter.classify_files(list(file_paths))

        for file_path_str in classification.parser_files:
            file_path = Path(file_path_str)
            self.logger.info(f"Parsing document: {file_path.name}")
            # Parsing can block on disk or a PDF read — keep it off the event
            # loop so one large document cannot stall other requests.
            try:
                text, extracted_images, parse_engine = await asyncio.to_thread(
                    self._parse_document, file_path, kb_dir=kb_dir
                )
            except SourcePageError as exc:
                # Parsing can succeed while the original PDF is unreadable.
                # Keep that document's failure isolated and visible (#1982).
                from deeptutor.knowledge.indexing_run import current_run

                self._pdf_documents.pop(str(file_path), None)
                self.logger.warning("Skipped %s: %s", file_path.name, exc)
                if run := current_run():
                    run.document(file_path, "failed", reason="invalid_source", detail=str(exc))
                continue
            page_documents = self._pdf_documents.pop(str(file_path), [])
            if page_documents:
                documents.extend(page_documents)
            else:
                self._append_if_nonempty(
                    documents,
                    file_path,
                    text,
                    parse_engine=parse_engine,
                    extracted_image_count=len(extracted_images),
                )
            self._append_visual_documents(documents, extracted_images, visual_candidates)

        for file_path_str in classification.text_files:
            file_path = Path(file_path_str)
            self.logger.info(f"Parsing text: {file_path.name}")
            text = await FileTypeRouter.read_text_file(str(file_path))
            self._append_if_nonempty(documents, file_path, text)

        for file_path_str in classification.image_files:
            path = Path(file_path_str)
            from deeptutor.services.parsing import get_parse_service

            parse_service = get_parse_service()
            supports = getattr(parse_service, "supports", lambda _path: False)
            if supports(path):
                self.logger.info(f"Parsing image with active document parser: {path.name}")
                text, extracted_images, parse_engine = await asyncio.to_thread(
                    self._parse_document, path, parse_service, kb_dir=kb_dir
                )
                if text.strip() or extracted_images:
                    self._append_if_nonempty(
                        documents,
                        path,
                        text,
                        parse_engine=parse_engine,
                        extracted_image_count=len(extracted_images),
                    )
                    self._append_visual_documents(documents, extracted_images, visual_candidates)
                else:
                    self.logger.warning(
                        "Skipped image with no usable content: %s", path.name
                    )
            else:
                self.logger.warning("Skipped image file: %s", path.name)

        for file_path_str in classification.unsupported:
            self.logger.warning(f"Skipped unsupported file: {Path(file_path_str).name}")

        from deeptutor.knowledge.indexing_run import current_run

        if run := current_run():
            accepted = {
                str(Path(doc.metadata["file_path"]).resolve())
                for doc in documents
                if isinstance(getattr(doc, "metadata", None), dict)
                and doc.metadata.get("file_path")
            }
            for name in (
                classification.parser_files + classification.text_files + classification.image_files
            ):
                source = Path(name)
                if str(source.resolve()) in accepted:
                    run.document(source, "embedding")
                elif (
                    run.data["documents"].get(run.source_key(source), {}).get("status") != "failed"
                ):
                    run.document(
                        source,
                        "failed",
                        reason="invalid_output",
                        detail="No usable document content.",
                    )
        return documents

    def _parse_document(
        self,
        file_path: Path,
        parse_service=None,  # noqa: ANN001
        *,
        kb_dir: Path | None = None,
    ) -> tuple[str, list[_ImageSource], str]:
        """Parse a document through the shared, engine-pluggable parse layer.

        Returns ``(text, extracted_images, engine)``. A parse failure (engine
        unavailable, unsupported format for the active engine, or models not
        ready) is logged and the file is skipped — matching the sibling
        LightRAG/GraphRAG pipelines — rather than aborting the whole batch.
        """
        from deeptutor.services.parsing import ParserError, get_parse_service

        try:
            parsed = (parse_service or get_parse_service()).parse(file_path)
        except ParserError as exc:
            self.logger.warning(
                f"Skipped {file_path.name}: the document-parsing engine could not "
                f"handle it ({exc})."
            )
            return "", [], ""

        text = parsed.markdown.strip() or self._text_from_blocks(parsed.blocks)
        if kb_dir is not None and file_path.suffix.lower() == ".pdf":
            import pymupdf

            from deeptutor.services.rag.source_pages import build_pdf_documents

            try:
                self._pdf_documents[str(file_path)] = build_pdf_documents(file_path, parsed, kb_dir)
            except (pymupdf.FileDataError, OSError) as exc:
                raise SourcePageError(f"Cannot read PDF page evidence: {exc}") from exc
        images = self._collect_asset_images(parsed.asset_dir, origin=file_path)
        if kb_dir is not None:
            from deeptutor.services.rag.visual_coverage import record_coverage

            candidates = collect_visual_assets(parsed, file_path, kb_dir)
            record_coverage(parsed, file_path, kb_dir, candidates)
            by_path = {candidate.path.resolve(): candidate for candidate in candidates}
            images = [
                _ImageSource(
                    path=image.path, origin=image.origin, visual=by_path[image.path.resolve()]
                )
                for image in images
                if image.path.resolve() in by_path
            ]
        return text, images, str(parsed.engine or "")

    @staticmethod
    def _append_visual_documents(
        documents: list[Any],
        images: list[_ImageSource],
        candidates: list[VisualAssetCandidate] | None,
    ) -> None:
        for image in images:
            if image.visual is None:
                continue
            record = image.visual.record
            if candidates is not None:
                candidates.append(image.visual)
            caption = record["caption"] or "Source figure"
            context = record["context"]
            text = f"[Source visual] {image.origin.name}: {caption}"
            if context:
                text += f"\nContext: {context}"
            if record.get("table_html"):
                text += f"\nStructured table: {record['table_html']}"
            if record.get("section"):
                text += f"\nSection: {record['section']}"
            documents.append(
                Document(
                    text=text,
                    metadata={
                        "file_name": image.origin.name,
                        "file_path": str(image.origin),
                        "content_type": "source_visual",
                        "visual_asset_id": record["asset_id"],
                        "source_document_id": record["source_document_id"],
                        "page": record["page_number"] or "",
                        "bbox": record["bbox"],
                        "caption": record["caption"],
                        "source_locator": record["source_locator"],
                    },
                )
            )

    @staticmethod
    def _text_from_blocks(blocks: list[dict] | None) -> str:
        """Fall back to concatenating block text when an engine emits no markdown."""
        if not blocks:
            return ""
        parts = [
            str(block.get("text") or block.get("content") or "").strip()
            for block in blocks
            if isinstance(block, dict)
        ]
        return "\n\n".join(part for part in parts if part)

    def _collect_asset_images(self, asset_dir: Path | None, *, origin: Path) -> list[_ImageSource]:
        """Gather images the parse engine extracted into ``asset_dir``.

        When the parse left no images in ``asset_dir`` this returns nothing and
        the document is indexed as text alone.
        """
        if not asset_dir or not Path(asset_dir).is_dir():
            return []
        images = [
            _ImageSource(path=child, origin=origin)
            for child in sorted(Path(asset_dir).iterdir())
            if child.is_file() and child.suffix.lower() in FileTypeRouter.IMAGE_EXTENSIONS
        ]
        if images:
            self.logger.info(
                f"Extracted {len(images)} image(s) from {origin.name} for visual assets"
            )
        return images

    def _append_if_nonempty(
        self,
        documents: list[Any],
        file_path: Path,
        text: str,
        *,
        parse_engine: str = "",
        extracted_image_count: int = 0,
    ) -> None:
        if text.strip():
            documents.append(
                Document(
                    text=text,
                    metadata={
                        "file_name": file_path.name,
                        "file_path": str(file_path),
                    },
                )
            )
            self.logger.info(f"Loaded: {file_path.name} ({len(text)} chars)")
        else:
            if file_path.suffix.lower() == ".pdf" and extracted_image_count:
                engine_label = parse_engine or "the active parser"
                self.logger.warning(
                    "Skipped empty document: %s. The %s engine extracted %d image(s) "
                    "but no text. This is usually a scanned PDF with no extractable text.",
                    file_path.name,
                    engine_label,
                    extracted_image_count,
                )
            else:
                self.logger.warning(f"Skipped empty document: {file_path.name}")
